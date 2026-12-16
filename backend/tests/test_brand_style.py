"""BellD 編輯風 (style 4): the @belld.ai Instagram look — 4:5 card, kicker/headline/description rules,
photo-like AI backgrounds — and the 品牌版型 defaults saved in user_settings."""
from app.schemas import Candidate
from app.services import ai, design

from .conftest import create_post

EDITORIAL = design.EDITORIAL_STYLE


def test_editorial_scheme_is_the_fifth_style():
    scheme = design.COLOR_SCHEMES[EDITORIAL]
    assert scheme.name == "BellD 編輯風" and scheme.accent == "#F26B21"
    assert design.is_editorial(scheme) and not design.is_editorial(design.COLOR_SCHEMES[0])


def test_editorial_defaults_to_photo_like_background():
    assert design.resolve(None, EDITORIAL, None)["visual_style"] == "photo"
    assert design.resolve(None, 0, None)["visual_style"] == design.DEFAULT_VISUAL_STYLE
    assert design.resolve(None, EDITORIAL, "abstract")["visual_style"] == "abstract"  # an explicit choice wins


def test_editorial_card_prompt_asks_for_kicker_and_short_headline():
    cand = Candidate(title="t", angle="a", hook="h")
    layout = design.LAYOUTS["top"]
    prompt = ai.prompt_card_texts(cand, layout, design.COLOR_SCHEMES[EDITORIAL], "en")
    assert "AGENT CREDENTIALS" in prompt and "Login expired. Now what?" in prompt
    classic = ai.prompt_card_texts(cand, layout, design.COLOR_SCHEMES[0], "en")
    assert "AGENT CREDENTIALS" not in classic


def test_create_editorial_post_is_portrait(client):
    post = create_post(client, style=EDITORIAL, language="en")
    assert post["status"] == "editing"
    canvas = post["canvas_json"]
    assert canvas["style"] == EDITORIAL and canvas["card"] == "editorial"
    assert (canvas["width"], canvas["height"]) == (1080, 1350)
    assert canvas["visual_style"] == "photo"


def test_regenerate_into_editorial_switches_visual_style(client):
    post = create_post(client, style=0)
    assert post["canvas_json"]["visual_style"] == "abstract"
    assert client.post(f"/api/posts/{post['id']}/generate", json={"style": EDITORIAL}).status_code == 202
    canvas = client.get(f"/api/posts/{post['id']}").json()["canvas_json"]
    assert canvas["style"] == EDITORIAL and canvas["visual_style"] == "photo"


def test_settings_keep_card_style_and_language(client):
    assert client.get("/api/settings").json()["card_style"] is None
    resp = client.put("/api/settings", json={"card_style": EDITORIAL, "default_language": "en"})
    assert resp.status_code == 200
    got = client.get("/api/settings").json()
    assert got["card_style"] == EDITORIAL and got["default_language"] == "en"
    assert client.put("/api/settings", json={"card_style": 9}).status_code == 422
    assert client.put("/api/settings", json={"default_language": "fr"}).status_code == 422
