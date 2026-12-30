"""TripMap link scope, one-use grants, non-destructive sync, date & order semantics."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256

from app.core.security import create_access_token
from app.models.book import Book
from app.models.tripmap_link import TripMapLink
from app.models.user import User

BASE = "/api/v1/integrations/tripmap"
START = "2027-01-01"
END = "2027-01-03"


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


async def _user(db, name):
    user = User(openid=f"tripmap_{name}", nickname=name, vip=True)
    db.add(user)
    await db.flush()
    return user, _bearer(create_access_token(data={"user_id": user.id}))


async def _book(client, headers):
    response = await client.post(
        "/api/v1/books",
        headers=headers,
        json={"title": "旅行账本", "start_date": START, "end_date": END},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _issue(client, headers, book_id):
    response = await client.post(f"{BASE}/books/{book_id}/pair-code", headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    data = response.json()["data"]
    assert len(data["code"]) == 22
    expires_at = datetime.fromisoformat(data["expires_at"])
    assert expires_at.tzinfo is not None
    assert timedelta(minutes=9) < expires_at - datetime.now(timezone.utc) < timedelta(minutes=11)
    return data["code"]


def _link_body(code, **updates):
    return {
        "code": code, "trip_id": "trip-A", "trip_name": "旅行计划",
        "start_date": START, "end_date": END, **updates,
    }


async def _link(client, code, **updates):
    response = await client.post(f"{BASE}/link", json=_link_body(code, **updates))
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    data = response.json()["data"]
    assert len(data["token"]) == 43
    return data


def _stop(external_id="stop-A", **updates):
    return {
        "external_id": external_id,
        "location": "西湖",
        "date": START,
        "period": "上午",
        "start_time": "09:30",
        "sort_order": 1,
        "latitude": 0,
        "longitude": 120.123456789,
        **updates,
    }


def _sync_body(stops, **updates):
    return {"trip_id": "trip-A", "trip_name": "旅行计划", "stops": stops, **updates}


async def _sync(client, token, stops, **updates):
    return await client.post(
        f"{BASE}/sync", headers=_bearer(token), json=_sync_body(stops, **updates)
    )


async def _get_schedules(client, owner, book_id):
    response = await client.get(f"/api/v1/books/{book_id}/schedules", headers=owner)
    assert response.status_code == 200, response.text
    return [s for g in response.json()["data"]["groups"] for s in g["schedules"]]


async def test_pair_code_creator_only_hashing_expiry_and_single_use(client, db_session):
    _, owner = await _user(db_session, "owner")
    _, guest = await _user(db_session, "guest")
    book = await _book(client, owner)
    path = f"{BASE}/books/{book['id']}"
    # Even an invited book member cannot create or inspect the integration grant.
    response = await client.post(
        f"/api/v1/books/{book['id']}/join",
        headers=guest, json={"invite_code": book["invite_code"]},
    )
    assert response.status_code == 200
    for method, suffix in (("GET", "status"), ("POST", "pair-code"), ("DELETE", "link")):
        assert (await client.request(method, f"{path}/{suffix}", headers=guest)).status_code == 403
        assert (await client.request(method, f"{path}/{suffix}")).status_code == 401
    assert (await client.get(f"{path}/status", headers=owner)).json()["data"]["linked"] is False

    first = await _issue(client, owner, book["id"])
    second = await _issue(client, owner, book["id"])
    assert first != second
    row = await db_session.get(TripMapLink, book["id"])
    assert row.pair_digest == sha256(second.encode()).hexdigest()
    assert row.token_digest is None
    assert (await client.post(f"{BASE}/link", json=_link_body(first))).status_code == 401

    # Expired grant cannot be redeemed; no token leaks and a fresh grant can replace it.
    row.pair_expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
    await db_session.flush()
    response = await client.post(f"{BASE}/link", json=_link_body(second))
    assert response.status_code == 401
    assert second not in response.text

    third = await _issue(client, owner, book["id"])
    # Wrong date range must not consume a valid grant.
    response = await client.post(f"{BASE}/link", json=_link_body(third, end_date="2027-01-04"))
    assert response.status_code == 409
    result = await _link(client, third)
    assert result["book_id"] == book["id"]
    assert result["book_title"] == "旅行账本"
    assert (result["start_date"], result["end_date"]) == (START, END)
    row = await db_session.get(TripMapLink, book["id"])
    assert row.pair_digest is None
    assert row.pair_expires_at is None
    assert row.token_digest == sha256(result["token"].encode()).hexdigest()
    assert (await client.post(f"{BASE}/link", json=_link_body(third))).status_code == 401
    # Linked accounts must explicitly unlink before another grant can be issued.
    assert (await client.post(f"{path}/pair-code", headers=owner)).status_code == 409
    status = (await client.get(f"{path}/status", headers=owner)).json()["data"]
    assert status == {"linked": True, "trip_name": "旅行计划", "last_synced_at": None}


async def test_sync_is_idempotent_preserves_manual_and_bill_association(client, db_session):
    _, owner = await _user(db_session, "sync_owner")
    book_id = (await _book(client, owner))["id"]
    other_id = (await _book(client, owner))["id"]
    for bid in (book_id, other_id):
        response = await client.post(
            f"/api/v1/books/{bid}/schedules",
            headers=owner, json={"location": "西湖", "date": START, "notes": "手工行程"},
        )
        assert response.status_code == 200
    manual = (await _get_schedules(client, owner, book_id))[0]
    token = (await _link(client, await _issue(client, owner, book_id)))["token"]

    stops = [_stop(sort_order=2), _stop("stop-B", location="灵隐寺", start_time="08:00", sort_order=0)]
    response = await _sync(client, token, stops)
    assert response.status_code == 200, response.text
    assert response.json()["data"] == {"created": 2, "updated": 0, "unchanged": 0, "stale": 0}
    result = await _get_schedules(client, owner, book_id)
    assert [s["location"] for s in result] == ["灵隐寺", "西湖", "西湖"]
    imported = result[1]
    assert imported["tripmap_imported"] is True
    assert imported["start_time"] == "09:30" and imported["sort_order"] == 2
    assert imported["latitude"] == 0 and imported["longitude"] == 120.1234568
    assert result[2] == manual
    assert manual["tripmap_imported"] is False
    assert len(await _get_schedules(client, owner, other_id)) == 1

    reply = await _sync(client, token, stops)
    assert reply.json()["data"] == {"created": 0, "updated": 0, "unchanged": 2, "stale": 0}
    # Locally edited notes are not managed by TripMap and must survive repeat sync.
    note = "本地独有备注"
    response = await client.put(
        f"/api/v1/books/{book_id}/schedules/{imported['id']}",
        headers=owner, json={"notes": note},
    )
    assert response.status_code == 200
    response = await _sync(client, token, stops)
    assert response.json()["data"] == {"created": 0, "updated": 0, "unchanged": 2, "stale": 0}
    updated = await _get_schedules(client, owner, book_id)
    assert updated[1]["notes"] == note
    bill_response = await client.post(
        f"/api/v1/books/{book_id}/bills",
        headers=owner,
        json={
            "category": "餐饮", "amount": 35, "date": START, "payer": "sync_owner",
            "schedule_id": imported["id"],
        },
    )
    assert bill_response.status_code == 200, bill_response.text
    # Remove one stop and move another. Origin ID remains stable even if location/time changes.
    next_snapshot = [_stop("stop-B", location="博物馆", date=END, start_time="13:15", sort_order=4)]
    response = await _sync(client, token, next_snapshot, trip_name="行程已更新")
    assert response.json()["data"] == {"created": 0, "updated": 1, "unchanged": 0, "stale": 1}
    result = await _get_schedules(client, owner, book_id)
    assert len(result) == 3
    assert result[0]["location"] == "博物馆" and result[0]["date"] == END
    assert result[1]["id"] == imported["id"]
    bills = (await client.get(f"/api/v1/books/{book_id}/bills", headers=owner)).json()["data"]
    assert bills["groups"][0]["bills"][0]["schedule_id"] == imported["id"]
    assert bills["groups"][0]["bills"][0]["amount"] == 35
    status = (await client.get(f"{BASE}/books/{book_id}/status", headers=owner)).json()["data"]
    assert status["trip_name"] == "行程已更新"
    assert datetime.fromisoformat(status["last_synced_at"]).tzinfo is not None
    book = (await client.get(f"/api/v1/books/{book_id}", headers=owner)).json()["data"]
    assert (book["title"], book["start_date"], book["end_date"]) == ("旅行账本", START, END)

    # Empty snapshot retains all previous imported rows, as well as manual rows.
    response = await _sync(client, token, [])
    assert response.json()["data"] == {"created": 0, "updated": 0, "unchanged": 0, "stale": 2}
    assert len(await _get_schedules(client, owner, book_id)) == 3


async def test_invalid_sync_is_atomic_credential_scope_and_book_lock(client, db_session):
    _, owner = await _user(db_session, "scope_owner")
    book_id = (await _book(client, owner))["id"]
    token = (await _link(client, await _issue(client, owner, book_id)))["token"]
    invalid_requests = [
        (_sync_body([_stop()], trip_id="trip-B"), 400),
        (_sync_body([_stop(), _stop("bad", date="2027-02-01")]), 400),
        (_sync_body([_stop(), _stop()]), 422),
        (_sync_body([_stop(start_time="25:00")]), 422),
        (_sync_body([_stop(latitude=100)]), 422),
        (_sync_body([_stop(date="2027-02-30")]), 422),
        (_sync_body([_stop(location=" ")]), 422),
        (_sync_body([_stop("bad", amount=5)]), 422),  # no financial fields
        (_sync_body([_stop(notes="不应同步私人备注")]), 422),
        (_sync_body([_stop(str(i)) for i in range(501)]), 422),
    ]
    for body, expected in invalid_requests:
        response = await client.post(f"{BASE}/sync", headers=_bearer(token), json=body)
        assert response.status_code == expected, response.text
    assert (await client.post(f"{BASE}/sync", headers=owner, json=_sync_body([_stop()]))).status_code == 401
    # Scoped bearer cannot be used with existing financial or account APIs.
    assert (
        await client.get(f"/api/v1/books/{book_id}/bills", headers=_bearer(token))
    ).status_code == 401
    assert await _get_schedules(client, owner, book_id) == []

    book = await db_session.get(Book, book_id)
    book.is_locked = True
    await db_session.flush()
    assert (await _sync(client, token, [_stop()])).status_code == 403
    assert await _get_schedules(client, owner, book_id) == []
    # Revocation remains available when a book is locked.
    assert (await client.delete(f"{BASE}/books/{book_id}/link", headers=owner)).status_code == 200
    assert (await _sync(client, token, [_stop()])).status_code == 401
    assert (
        await client.post(f"{BASE}/books/{book_id}/pair-code", headers=owner)
    ).status_code == 403


async def test_revoke_pending_relink_and_creator_change(client, db_session):
    _, owner = await _user(db_session, "revoke_owner")
    replacement, new_owner = await _user(db_session, "revoke_new")
    book_id = (await _book(client, owner))["id"]
    path = f"{BASE}/books/{book_id}"
    code = await _issue(client, owner, book_id)
    assert (await client.delete(f"{path}/link", headers=owner)).status_code == 200
    assert (await client.post(f"{BASE}/link", json=_link_body(code))).status_code == 401
    token = (await _link(client, await _issue(client, owner, book_id)))["token"]
    assert (await _sync(client, token, [_stop()])).status_code == 200
    # TripMap can revoke its own linked credential, without deleting imported rows.
    assert (await client.delete(f"{BASE}/link", headers=_bearer(token))).status_code == 200
    assert (await _sync(client, token, [_stop()])).status_code == 401
    assert (await client.get(f"{path}/status", headers=owner)).json()["data"]["linked"] is False
    token2 = (await _link(client, await _issue(client, owner, book_id)))["token"]
    assert token2 != token
    assert (await _sync(client, token2, [_stop()])).json()["data"]["unchanged"] == 1
    assert len(await _get_schedules(client, owner, book_id)) == 1

    # Ownership changes invalidate credentials issued by the previous creator.
    book = await db_session.get(Book, book_id)
    book.creator_id = replacement.id
    await db_session.flush()
    assert (await _sync(client, token2, [_stop()])).status_code == 401
    assert (await client.get(f"{path}/status", headers=new_owner)).json()["data"]["linked"] is False
    assert (await client.delete(f"{path}/link", headers=owner)).status_code == 403
    token3 = (await _link(client, await _issue(client, new_owner, book_id)))["token"]
    assert (await _sync(client, token3, [_stop()])).json()["data"]["unchanged"] == 1


async def test_link_requires_travel_range(client, db_session):
    user, owner = await _user(db_session, "legacy_user")
    book = Book(creator_id=user.id, title="旧账本")
    db_session.add(book)
    await db_session.flush()
    assert (
        await client.post(f"{BASE}/books/{book.id}/pair-code", headers=owner)
    ).status_code == 400
