"""QR scan preview, explicit approval, private claim, revocation and expiry."""

from datetime import datetime, timedelta, timezone
import secrets
from hashlib import sha256

from sqlalchemy import func, select

from app.models.book import Book
from app.models.tripmap_link import TripMapLink
from app.models.tripmap_qr_session import TripMapQrSession
from tests.test_tripmap_integration import (
    BASE, END, START, _bearer, _book, _issue, _link, _link_body, _stop, _sync, _user,
)

QR = f"{BASE}/qr"
TRIP = {
    "trip_id": "trip-A", "trip_name": "厦门三日游",
    "start_date": START, "end_date": END,
}


async def _start(client, **override):
    response = await client.post(f"{QR}/start", json={**TRIP, **override})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    data = response.json()["data"]
    assert len(data["code"]) == 22
    assert len(data["poll_token"]) == 43
    assert timedelta(minutes=4) < datetime.fromisoformat(data["expires_at"]) - datetime.now(timezone.utc) < timedelta(minutes=6)
    return data


async def _scan(client, endpoint, grant, book_id, headers=None):
    return await client.post(
        f"{QR}/{endpoint}", headers=headers,
        json={"book_id": book_id, "code": grant["code"]},
    )


async def _poll(client, grant):
    response = await client.post(f"{QR}/status", json={"poll_token": grant["poll_token"]})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()["data"]


async def _cancel(client, grant):
    response = await client.post(f"{QR}/cancel", json={"poll_token": grant["poll_token"]})
    assert response.status_code == 200, response.text
    return response.json()["data"]["cancelled"]


async def _qr_row(db_session, grant):
    return (
        await db_session.execute(select(TripMapQrSession).where(
            TripMapQrSession.poll_digest == sha256(grant["poll_token"].encode()).hexdigest()
        ))
    ).scalar_one()


async def test_qr_requires_creator_preview_approval_and_private_claim(client, db_session):
    _, owner = await _user(db_session, "qr_owner")
    _, member = await _user(db_session, "qr_member")
    book = await _book(client, owner)
    book_id = book["id"]
    assert (await client.post(
        f"/api/v1/books/{book_id}/join", headers=member,
        json={"invite_code": book["invite_code"]},
    )).status_code == 200
    grant = await _start(client)
    row = await _qr_row(db_session, grant)
    assert row.code_digest == sha256(grant["code"].encode()).hexdigest()
    assert row.poll_digest == sha256(grant["poll_token"].encode()).hexdigest()
    assert row.code_digest != row.poll_digest
    assert await _poll(client, grant) == {"status": "pending", "link": None}
    assert (await _scan(client, "preview", grant, book_id)).status_code == 401
    for endpoint in ("preview", "approve"):
        response = await _scan(client, endpoint, grant, book_id, member)
        assert response.status_code == 403
        assert response.headers["cache-control"] == "no-store"
    # The QR scan code is not a poll token, not a manual pair code, not a bearer.
    assert (
        await client.post(f"{QR}/status", json={"poll_token": grant["code"]})
    ).status_code == 422
    assert (
        await client.post(f"{BASE}/link", json=_link_body(grant["code"]))
    ).status_code == 401
    assert (await _sync(client, grant["poll_token"], [_stop()])).status_code == 401
    response = await _scan(client, "preview", grant, book_id, owner)
    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "trip_name": TRIP["trip_name"], "start_date": START, "end_date": END,
        "expires_at": grant["expires_at"],
    }
    assert await _poll(client, grant) == {"status": "pending", "link": None}
    assert row.approved_book_id is None and row.claimed_at is None
    assert (await _scan(client, "approve", grant, book_id, owner)).json()["data"] == {"approved": True}
    assert (await _scan(client, "approve", grant, book_id, owner)).json()["data"] == {"approved": True}
    assert row.claimed_at is None
    assert await db_session.get(TripMapLink, book_id) is None
    assert (await client.get(f"{BASE}/books/{book_id}/status", headers=owner)).json()["data"]["linked"] is False

    linked = await _poll(client, grant)
    assert linked["status"] == "linked"
    assert linked["link"]["book_id"] == book_id
    assert linked["link"]["book_title"] == "旅行账本"
    assert (linked["link"]["start_date"], linked["link"]["end_date"]) == (START, END)
    token = linked["link"]["token"]
    assert len(token) == 43 and token != grant["poll_token"]
    assert row.claimed_at is not None
    assert (await db_session.get(TripMapLink, book_id)).token_digest == sha256(token.encode()).hexdigest()
    # A lost successful HTTP response can be recovered, but cancel cannot unlink.
    assert await _poll(client, grant) == linked
    assert await _cancel(client, grant) is False
    assert await _poll(client, grant) == linked
    assert (await _scan(client, "approve", grant, book_id, owner)).status_code == 409
    assert (await _sync(client, token, [_stop()])).status_code == 200
    row.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
    await db_session.flush()
    assert await _poll(client, grant) == {"status": "expired", "link": None}
    assert await _cancel(client, grant) is False
    assert (await _sync(client, token, [_stop()])).json()["data"]["unchanged"] == 1


async def test_qr_reservation_exclusive_and_manual_code_still_works_after_cancel(client, db_session):
    _, owner = await _user(db_session, "qr_res_owner")
    first_book = (await _book(client, owner))["id"]
    second_book = (await _book(client, owner))["id"]
    manual_code = await _issue(client, owner, first_book)
    first = await _start(client)
    second = await _start(client, trip_name="另一份计划")
    assert (await _scan(client, "approve", first, first_book, owner)).status_code == 200
    # Neither another QR nor a manual code can claim a reserved book.
    assert (await _scan(client, "approve", second, first_book, owner)).status_code == 409
    assert (await _scan(client, "approve", first, second_book, owner)).status_code == 409
    assert (
        await client.post(f"{BASE}/books/{first_book}/pair-code", headers=owner)
    ).status_code == 409
    assert (
        await client.post(f"{BASE}/link", json=_link_body(manual_code))
    ).status_code == 409
    assert await _cancel(client, first) is True
    assert await _cancel(client, first) is True
    assert await _poll(client, first) == {"status": "cancelled", "link": None}
    assert (await _scan(client, "approve", first, first_book, owner)).status_code == 410
    # A pending grant predating QR approval was not consumed by cancellation.
    result = await _link(client, manual_code)
    assert result["book_id"] == first_book
    assert (await _scan(client, "approve", second, first_book, owner)).status_code == 409
    assert await _cancel(client, second) is True  # unapproved cancellation


async def test_qr_creator_revoke_prevents_claim_and_replay_replacement(client, db_session):
    _, owner = await _user(db_session, "qr_rev_owner")
    book_id = (await _book(client, owner))["id"]
    revoke = f"{BASE}/books/{book_id}/link"
    old_manual = await _issue(client, owner, book_id)
    first = await _start(client)
    assert (await _scan(client, "approve", first, book_id, owner)).status_code == 200
    assert (await client.delete(revoke, headers=owner)).status_code == 200
    assert await _poll(client, first) == {"status": "cancelled", "link": None}
    assert (await client.post(f"{BASE}/link", json=_link_body(old_manual))).status_code == 401

    second = await _start(client)
    manual_code = await _issue(client, owner, book_id)
    assert (await _scan(client, "approve", second, book_id, owner)).status_code == 200
    result = await _poll(client, second)
    assert result["status"] == "linked"
    token = result["link"]["token"]
    assert (await client.post(f"{BASE}/link", json=_link_body(manual_code))).status_code == 401
    assert (await _sync(client, token, [_stop()])).status_code == 200
    assert (await client.delete(revoke, headers=owner)).status_code == 200
    assert await _poll(client, second) == {"status": "cancelled", "link": None}
    assert (await _sync(client, token, [_stop()])).status_code == 401
    replacement = await _link(client, await _issue(client, owner, book_id))
    assert replacement["token"] != token
    assert await _poll(client, second) == {"status": "cancelled", "link": None}
    assert (await _sync(client, replacement["token"], [_stop()])).json()["data"]["unchanged"] == 1
    assert (await client.delete(f"{BASE}/link", headers=_bearer(replacement["token"]))).status_code == 200
    third = await _start(client)
    assert (await _scan(client, "approve", third, book_id, owner)).status_code == 200
    token3 = (await _poll(client, third))["link"]["token"]
    assert (await client.delete(f"{BASE}/link", headers=_bearer(token3))).status_code == 200
    assert await _poll(client, third) == {"status": "cancelled", "link": None}


async def test_qr_claim_rechecks_dates_lock_and_current_creator(client, db_session):
    _, owner = await _user(db_session, "qr_lock_owner")
    new_owner, headers = await _user(db_session, "qr_lock_new")
    book_id = (await _book(client, owner))["id"]
    book = await db_session.get(Book, book_id)
    wrong = await _start(client, end_date="2027-01-04")
    assert (await _scan(client, "preview", wrong, book_id, owner)).status_code == 409
    assert (await _scan(client, "approve", wrong, book_id, owner)).status_code == 409
    assert await _poll(client, wrong) == {"status": "pending", "link": None}

    first = await _start(client)
    assert (await _scan(client, "approve", first, book_id, owner)).status_code == 200
    book.is_locked = True
    await db_session.flush()
    assert await _poll(client, first) == {"status": "cancelled", "link": None}
    second = await _start(client)
    assert (await _scan(client, "preview", second, book_id, owner)).status_code == 403
    book.is_locked = False
    await db_session.flush()
    assert (await _scan(client, "approve", second, book_id, owner)).status_code == 200
    book.end_date = "2027-01-04"
    await db_session.flush()
    assert await _poll(client, second) == {"status": "cancelled", "link": None}

    third = await _start(client, end_date="2027-01-04")
    assert (await _scan(client, "approve", third, book_id, owner)).status_code == 200
    book.creator_id = new_owner.id
    await db_session.flush()
    assert await _poll(client, third) == {"status": "cancelled", "link": None}
    assert await db_session.get(TripMapLink, book_id) is None
    fourth = await _start(client, end_date="2027-01-04")
    assert (await _scan(client, "approve", fourth, book_id, headers)).status_code == 200
    assert (await _poll(client, fourth))["status"] == "linked"


async def test_qr_expiry_and_bounded_cleanup_no_secret_leaks(client, db_session):
    _, owner = await _user(db_session, "qr_expire_owner")
    book_id = (await _book(client, owner))["id"]
    grant = await _start(client)
    row = await _qr_row(db_session, grant)
    old = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=2)
    row.expires_at = old
    await db_session.flush()
    for endpoint in ("preview", "approve"):
        response = await _scan(client, endpoint, grant, book_id, owner)
        assert response.status_code == 410
        assert grant["code"] not in response.text
        assert grant["poll_token"] not in response.text
    assert await _poll(client, grant) == {"status": "expired", "link": None}
    assert await _cancel(client, grant) is False
    assert await _poll(client, {"poll_token": secrets.token_urlsafe(32)}) == {"status": "expired", "link": None}
    assert await _cancel(client, {"poll_token": secrets.token_urlsafe(32)}) is False
    # At most 50 expired records are removed per new session.
    for _ in range(50):
        db_session.add(TripMapQrSession(
            code_digest=sha256(secrets.token_bytes(16)).hexdigest(),
            poll_digest=sha256(secrets.token_bytes(32)).hexdigest(),
            expires_at=old,
            **TRIP,
        ))
    await db_session.flush()
    new_grant = await _start(client)
    count = (await db_session.execute(select(func.count()).select_from(TripMapQrSession))).scalar_one()
    assert count == 2
    assert await _poll(client, grant) == {"status": "expired", "link": None}
    assert await _poll(client, new_grant) == {"status": "pending", "link": None}
