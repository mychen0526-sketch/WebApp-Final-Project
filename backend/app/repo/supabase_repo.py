"""Supabase (PostgREST) repo using the service-role key.

The service role bypasses RLS, so every post query filters by user_id here.
Conditional updates (`.in_("status", expected)`) run as a single UPDATE ... WHERE,
which Postgres applies atomically per row.
"""
import json
import logging
import time
from collections.abc import Iterable

from supabase import Client

log = logging.getLogger(__name__)
# A missing posts.generation_progress column (migration 0006 not run yet) is checked again after this
PROGRESS_RECHECK_SECONDS = 300


# user_settings columns added by migration 0007 (品牌版型)
BRAND_STYLE_COLUMNS = ("card_style", "default_language")


class SupabaseRepo:
    def __init__(self, client: Client) -> None:
        self.db = client
        self._progress_column: bool | None = None
        self._progress_checked = 0.0

    def supports_generation_progress(self) -> bool:
        """Whether posts.generation_progress exists (migration 0006). Until it does, generation
        runs as before, only without live steps on Lambda."""
        now = time.monotonic()
        if self._progress_column is None or (
            not self._progress_column and now - self._progress_checked > PROGRESS_RECHECK_SECONDS
        ):
            try:
                self.db.table("posts").select("generation_progress").limit(1).execute()
                self._progress_column = True
            except Exception as exc:  # noqa: BLE001 - PostgREST: column does not exist
                log.warning("posts.generation_progress unavailable (run migration 0006): %s", exc)
                self._progress_column = False
            self._progress_checked = now
        return self._progress_column

    # ---------- posts ----------
    def create_post(self, data: dict) -> dict:
        return self.db.table("posts").insert(data).execute().data[0]

    def get_post(self, user_id, post_id):
        rows = self.db.table("posts").select("*").eq("id", post_id).eq("user_id", user_id).limit(1).execute().data
        return rows[0] if rows else None

    def list_posts(self, user_id, status=None):
        query = self.db.table("posts").select("*").eq("user_id", user_id)
        if status:
            query = query.eq("status", status)
        return query.order("updated_at", desc=True).execute().data

    def update_post(self, user_id, post_id, changes, expected=None):
        query = self.db.table("posts").update(changes).eq("id", post_id).eq("user_id", user_id)
        if expected is not None:
            query = query.in_("status", [str(s) for s in expected])
        rows = query.execute().data
        return rows[0] if rows else None

    def delete_post(self, user_id, post_id, expected: Iterable[str]) -> bool:
        rows = (
            self.db.table("posts")
            .delete()
            .eq("id", post_id)
            .eq("user_id", user_id)
            .in_("status", [str(s) for s in expected])
            .execute()
            .data
        )
        return bool(rows)

    def claim_due_scheduled(self, now_iso_value):
        return (
            self.db.table("posts")
            .update({"status": "publishing"})
            .eq("status", "scheduled")
            .lte("scheduled_at", now_iso_value)
            .execute()
            .data
        )

    def fail_stale_generating(self, before_iso, message):
        rows = (
            self.db.table("posts")
            .update({"status": "generation_failed", "generation_error": message})
            .eq("status", "generating")
            .lt("updated_at", before_iso)
            .execute()
            .data
        )
        return len(rows)

    def list_stale_publishing(self, before_iso):
        return (
            self.db.table("posts")
            .select("*")
            .eq("status", "publishing")
            .lt("updated_at", before_iso)
            .execute()
            .data
        )

    def list_posts_citing(self, news_id, urls):
        """Posts whose canvas (or a saved version's canvas) cites this Newsio article.
        news_id / urls are built from Newsio's /changes, never from user input."""
        cols = "id,user_id,status,canvas_json,versions"
        found = {
            row["id"]: row
            for row in self.db.table("posts").select(cols).like("canvas_json->reference->>url", f"%/n/{news_id}%").execute().data
        }
        for url in urls:  # versions is a jsonb array: match by containment, one known URL form at a time
            probe = json.dumps([{"canvas_json": {"reference": {"url": url}}}])
            for row in self.db.table("posts").select(cols).filter("versions", "cs", probe).execute().data:
                found.setdefault(row["id"], row)
        return list(found.values())

    # ---------- images ----------
    def add_image(self, post_id, source, storage_path, public_url):
        row = {"post_id": post_id, "source": source, "storage_path": storage_path, "public_url": public_url}
        return self.db.table("post_images").insert(row).execute().data[0]

    def list_images(self, post_id):
        return self.db.table("post_images").select("*").eq("post_id", post_id).order("created_at").execute().data

    # ---------- templates ----------
    def add_template(self, user_id, data):
        return self.db.table("templates").insert({"user_id": user_id, **data}).execute().data[0]

    def list_templates(self, user_id):
        return self.db.table("templates").select("*").eq("user_id", user_id).order("created_at", desc=True).execute().data

    def get_template(self, user_id, template_id):
        rows = self.db.table("templates").select("*").eq("id", template_id).eq("user_id", user_id).limit(1).execute().data
        return rows[0] if rows else None

    def delete_template(self, user_id, template_id):
        rows = self.db.table("templates").delete().eq("id", template_id).eq("user_id", user_id).execute().data
        return bool(rows)

    # ---------- publications ----------
    def list_publications(self, post_id):
        return self.db.table("publications").select("*").eq("post_id", post_id).execute().data

    def upsert_publication(self, post_id, platform, changes):
        row = {"post_id": post_id, "platform": platform, **changes}
        return self.db.table("publications").upsert(row, on_conflict="post_id,platform").execute().data[0]

    # ---------- accounts ----------
    def list_accounts(self, user_id):
        return self.db.table("social_accounts").select("*").eq("user_id", user_id).execute().data

    def get_account(self, user_id, platform):
        rows = (
            self.db.table("social_accounts").select("*").eq("user_id", user_id).eq("platform", platform).execute().data
        )
        return rows[0] if rows else None

    def upsert_account(self, user_id, platform, data):
        row = {"user_id": user_id, "platform": platform, **data}
        return self.db.table("social_accounts").upsert(row, on_conflict="user_id,platform").execute().data[0]

    def update_account(self, user_id, platform, changes):
        rows = (
            self.db.table("social_accounts").update(changes).eq("user_id", user_id).eq("platform", platform).execute().data
        )
        return rows[0] if rows else None

    def list_expiring_accounts(self, before_iso):
        return (
            self.db.table("social_accounts")
            .select("*")
            .lt("token_expires_at", before_iso)
            .is_("auth_error", "null")
            .execute()
            .data
        )

    def delete_account(self, user_id, platform):
        rows = self.db.table("social_accounts").delete().eq("user_id", user_id).eq("platform", platform).execute().data
        return bool(rows)

    # ---------- settings / feedback ----------
    def get_settings(self, user_id):
        rows = self.db.table("user_settings").select("*").eq("user_id", user_id).execute().data
        return rows[0] if rows else None

    def upsert_settings(self, user_id, data):
        row = {"user_id": user_id, **data}
        try:
            return self.db.table("user_settings").upsert(row, on_conflict="user_id").execute().data[0]
        except Exception as exc:  # noqa: BLE001 - PostgREST: column does not exist
            brand = {k for k in BRAND_STYLE_COLUMNS if k in row}
            if not brand or not any(k in str(exc) for k in brand):
                raise
            # migration 0007 not applied yet: save the rest; the style then lives only in the browser
            log.warning("user_settings.%s unavailable (run migration 0007): %s", "/".join(sorted(brand)), exc)
            rest = {k: v for k, v in row.items() if k not in brand}
            return self.db.table("user_settings").upsert(rest, on_conflict="user_id").execute().data[0]

    def add_feedback(self, user_id, post_id, rating):
        row = {"user_id": user_id, "post_id": post_id, "rating": rating}
        return self.db.table("generation_feedback").insert(row).execute().data[0]

    def list_feedback(self, user_id, limit=20):
        rows = (
            self.db.table("generation_feedback")
            .select("*, posts(title)")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
            .data
        )
        for row in rows:
            post = row.pop("posts", None) or {}
            row["post_title"] = post.get("title")
        return rows
