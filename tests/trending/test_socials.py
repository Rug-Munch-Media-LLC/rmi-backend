from app.trending.socials import apply_socials


def _item():
    return {
        "chain": "base",
        "token": "0xabc",
        "icon_url": "/api/v1/tokens/icon-fallback/base/0xabc.png",
        "icon_source": "fallback",
        "website": None,
        "twitter": None,
        "telegram": None,
        "null_reasons": {
            "website": "socials_not_indexed",
            "twitter": "socials_not_indexed",
            "telegram": "socials_not_indexed",
        },
    }


def test_overlays_https_fields_and_clears_reasons():
    items = {"base:0xabc": _item()}
    socials = {
        "base:0xabc": {
            "icon_url": "https://cdn.example/i.png",
            "website": "https://x.io",
            "twitter": "https://x.com/x",
            "telegram": "",
            "source": "dexscreener",
        }
    }
    assert apply_socials(items, socials) == 1
    it = items["base:0xabc"]
    assert it["icon_url"] == "https://cdn.example/i.png"
    assert it["icon_source"] == "dexscreener"
    assert it["website"] == "https://x.io"
    assert "website" not in it["null_reasons"]
    assert it["telegram"] is None


def test_rejects_non_https_and_keeps_fallback():
    items = {"base:0xabc": _item()}
    socials = {
        "base:0xabc": {
            "icon_url": "http://insecure/i.png",
            "website": "javascript:alert(1)",
        }
    }
    apply_socials(items, socials)
    it = items["base:0xabc"]
    assert it["icon_url"].startswith("/api/")
    assert it["website"] is None


def test_missing_row_leaves_item_untouched():
    items = {"base:0xabc": _item()}
    assert apply_socials(items, {}) == 0
    assert items["base:0xabc"]["icon_source"] == "fallback"
