"""robots.txt, the sitemap, real 404s, and the link previews chat apps read"""

import store
from tests.conftest import LISTING


def make_listing(person, **changes) -> dict:
    seller = person("seller@example.com", verified=True)
    return store.create_listing(seller.id, {**LISTING, "description": "Flat land with 200 coconut trees.", **changes})


def test_robots_txt_points_to_the_sitemap(client):
    res = client.get("/robots.txt")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/plain")
    body = res.text
    assert "Sitemap: https://smartland.app/sitemap.xml" in body
    assert "Disallow: /api/" in body
    assert "Disallow: /account" in body
    assert "Allow: /listing/" in body


def test_sitemap_lists_pages_and_active_listings_only(client, person):
    live = make_listing(person)
    owner = store.listing_owner(live["id"])
    gone = store.create_listing(owner, {**LISTING, "title": "Old lot", "description": ""})
    store.set_listing_status(owner, gone["id"], "removed")
    res = client.get("/sitemap.xml")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/xml")
    assert "<urlset" in res.text
    assert "<loc>https://smartland.app/check</loc>" in res.text
    assert f"<loc>https://smartland.app/listing/{live['id']}</loc><lastmod>{live['updated_at'][:10]}</lastmod>" in res.text
    assert gone["id"] not in res.text


def test_unknown_page_is_a_real_404(client):
    res = client.get("/nonexistent-page-xyz")
    assert res.status_code == 404
    assert '<div id="root">' in res.text
    assert '<meta name="robots" content="noindex, nofollow" />' in res.text


def test_unknown_api_path_is_json_404(client):
    res = client.get("/api/no-such-thing")
    assert res.status_code == 404
    assert res.json() == {"detail": "Not Found"}


def test_known_pages_are_200_with_their_own_canonical(client):
    for path in ("/", "/check", "/listings", "/listings/farm-lots", "/business/leads/abc"):
        assert client.get(path).status_code == 200, path
    assert '<link rel="canonical" href="https://smartland.app/check" />' in client.get("/check").text


def test_private_pages_are_noindex(client):
    for path in ("/account", "/messages/abc", "/listings/mine", "/reports/x", "/shared/token"):
        res = client.get(path)
        assert res.status_code == 200, path
        assert '<meta name="robots" content="noindex, nofollow" />' in res.text, path
        assert 'rel="canonical"' not in res.text, path


def test_listing_page_has_its_own_preview(client, person):
    listing = make_listing(person)
    res = client.get(f"/listing/{listing['id']}")
    assert res.status_code == 200
    title = "Coconut farm near the highway · Sabang · ₱2,500,000 | SmartLand"
    assert f"<title>{title}</title>" in res.text
    assert f'<meta property="og:title" content="{title}" />' in res.text
    assert f'<meta property="og:url" content="https://smartland.app/listing/{listing["id"]}" />' in res.text
    assert '<meta property="og:image" content="https://smartland.app/img/hero-land.jpg" />' in res.text
    assert '<meta name="twitter:card" content="summary_large_image" />' in res.text
    summary = "Farm lot for sale in Sabang, Lipa, Batangas, ₱2,500,000. Flat land with 200 coconut trees."
    assert f'<meta property="og:description" content="{summary}" />' in res.text
    # One of each, not the defaults left next to the listing's own
    assert res.text.count('property="og:title"') == 1
    assert res.text.count('name="description"') == 1
    assert "noindex" not in res.text


def test_listing_preview_uses_the_first_photo(client, person):
    listing = make_listing(person)
    photo = store.add_photo(listing["id"], "a" * 64, "image/jpeg", 1000, "Coconut trees")
    res = client.get(f"/listing/{listing['id']}")
    assert f'content="https://smartland.app/api/listings/{listing["id"]}/photos/{photo["id"]}"' in res.text


def test_listing_preview_is_escaped(client, person):
    listing = make_listing(person, title='Lot <script>alert("x")</script> & more')
    res = client.get(f"/listing/{listing['id']}")
    assert res.status_code == 200
    assert "<script>alert" not in res.text
    assert "Lot &lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; more" in res.text


def test_missing_listing_is_404(client):
    res = client.get("/listing/does-not-exist")
    assert res.status_code == 404
    assert "noindex" in res.text
