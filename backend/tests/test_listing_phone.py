"""The seller's phone number is only given to signed-in people who ask for it"""

from tests.conftest import LISTING


def post(client, seller) -> str:
    res = client.post("/api/listings", json=LISTING, headers=seller.headers)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_listing_page_leaves_out_the_phone(client, person):
    seller, buyer = person("seller@example.com"), person("buyer@example.com")
    lid = post(client, seller)
    assert "contact_phone" not in client.get(f"/api/listings/{lid}").json()
    assert "contact_phone" not in client.get(f"/api/listings/{lid}", headers=buyer.headers).json()


def test_seller_still_sees_their_own_phone(client, person):
    seller = person("seller@example.com")
    lid = post(client, seller)
    assert client.get(f"/api/listings/{lid}", headers=seller.headers).json()["contact_phone"] == LISTING["contact_phone"]


def test_phone_needs_sign_in(client, person):
    lid = post(client, person("seller@example.com"))
    assert client.get(f"/api/listings/{lid}/phone").status_code == 401


def test_signed_in_buyer_gets_the_phone(client, person):
    seller, buyer = person("seller@example.com"), person("buyer@example.com")
    lid = post(client, seller)
    res = client.get(f"/api/listings/{lid}/phone", headers=buyer.headers)
    assert res.status_code == 200
    assert res.json() == {"phone": LISTING["contact_phone"]}


def test_missing_listing_has_no_phone(client, person):
    assert client.get("/api/listings/nope/phone", headers=person("buyer@example.com").headers).status_code == 404
