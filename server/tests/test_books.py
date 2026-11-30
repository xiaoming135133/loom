from __future__ import annotations

from io import BytesIO

from PIL import Image


def make_png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (96, 64), "#f4f0e5").save(buffer, format="PNG")
    return buffer.getvalue()


def test_books_seeded_and_bound_to_demo_nodes(client):
    boot = client.get("/api/bootstrap").json()
    books = {book["id"]: book for book in boot["books"]}
    assert "book-demo-calculus" in books
    assert books["book-demo-calculus"]["title"] == "高等数学（第七版）上册"

    node = next(item for item in boot["nodes"] if item["id"] == "node-limit-sequence")
    assert node["book_id"] == "book-demo-calculus"
    assert node["book_title"] == "高等数学（第七版）上册"
    assert node["path"].startswith("高等数学（第七版）上册 / ")


def test_book_registration_with_and_without_title_page(client):
    manual = client.post(
        "/api/books",
        data={"title": "线性代数（第六版）", "author": "同济大学数学系"},
    )
    assert manual.status_code == 201, manual.text
    body = manual.json()
    assert body["status"] == "registered"
    assert body["title_page_url"] is None

    with_page = client.post(
        "/api/books",
        data={
            "title": "概率论与数理统计（第四版）",
            "author": "盛骤",
            "publisher": "高等教育出版社",
            "edition": "第4版",
            "isbn": "9787040238969",
        },
        files={"title_page": ("cover.png", make_png(), "image/png")},
    )
    assert with_page.status_code == 201, with_page.text
    page = with_page.json()
    assert page["status"] == "manual_required"
    assert page["title_page_url"].startswith("/uploads/")
    assert page["trace"]["mode"] == "manual-required"

    listed = client.get("/api/books").json()["books"]
    assert {item["id"] for item in listed} >= {body["id"], page["id"]}


def test_binding_chapter_cascades_and_filters_search(client):
    book = client.post("/api/books", data={"title": "线性代数（第六版）"}).json()
    bind = client.patch("/api/nodes/chapter-limits", json={"book_id": book["id"]})
    assert bind.status_code == 200, bind.text
    assert bind.json()["node"]["book_id"] == book["id"]

    boot = client.get("/api/bootstrap").json()
    chapter = next(item for item in boot["nodes"] if item["id"] == "chapter-limits")
    epsilon = next(item for item in boot["nodes"] if item["id"] == "node-epsilon-delta")
    assert chapter["book_title"] == "线性代数（第六版）"
    assert chapter["path"].startswith("线性代数（第六版） / ")
    assert epsilon["book_id"] == book["id"]

    found = client.get(
        "/api/search", params={"q": "ε-δ", "book_id": book["id"]}
    ).json()["results"]
    assert found
    assert all(item["bookId"] == book["id"] for item in found)

    missing = client.get(
        "/api/search", params={"q": "ε-δ", "book_id": "book-not-exist"}
    ).json()
    assert missing["results"] == []


def test_book_validation_and_title_page_replace(client):
    assert client.post("/api/books", data={"author": "缺少书名"}).status_code == 422
    assert (
        client.post(
            "/api/books",
            data={"title": "坏图片"},
            files={"title_page": ("x.txt", b"not an image", "text/plain")},
        ).status_code
        == 415
    )
    assert (
        client.patch(
            "/api/nodes/chapter-limits", json={"book_id": "book-not-exist"}
        ).status_code
        == 422
    )

    book = client.post("/api/books", data={"title": "待换扉页"}).json()
    replaced = client.post(
        f"/api/books/{book['id']}/title-page",
        files={"title_page": ("new.png", make_png(), "image/png")},
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["status"] == "manual_required"
    assert replaced.json()["title_page_url"].endswith(".png")
