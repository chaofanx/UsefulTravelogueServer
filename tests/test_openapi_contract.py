"""OpenAPI 契约测试 — 确保所有 JSON 接口都声明了强类型响应模型。"""

from app.main import app


def test_all_v1_json_endpoints_have_typed_response_schema():
    """除文件导出外，所有 /api/v1 接口都应生成具名响应 Schema（禁止 response_model=None）。"""
    spec = app.openapi()
    schemas = spec.get("components", {}).get("schemas", {})

    for path, methods in spec.get("paths", {}).items():
        if not path.startswith("/api/v1/"):
            continue
        if path == "/api/v1/books/{book_id}/export":
            continue
        for method, operation in methods.items():
            resp_200 = operation.get("responses", {}).get("200", {})
            json_content = resp_200.get("content", {}).get("application/json", {})
            schema = json_content.get("schema", {})
            ref = schema.get("$ref")
            assert ref, f"{method.upper()} {path} 缺少具名 response_model（schema={schema}）"
            model_name = ref.rsplit("/", 1)[-1]
            assert model_name.startswith("ApiResponse") or model_name == "LoginResponse", (
                f"{method.upper()} {path} 的响应模型 {model_name} 未包裹在统一信封中"
            )
            assert model_name in schemas


def test_book_schemas_expose_expected_fields():
    """核对前端依赖的关键响应字段未遗漏。"""
    spec = app.openapi()
    schemas = spec["components"]["schemas"]

    book_detail_props = schemas["BookDetail"]["properties"]
    for field in ("creator_id", "start_date", "end_date", "ended", "members"):
        assert field in book_detail_props, f"BookDetail 缺少字段 {field}"

    book_item_props = schemas["BookListItem"]["properties"]
    for field in ("creator_id", "start_date", "end_date", "ended"):
        assert field in book_item_props, f"BookListItem 缺少字段 {field}"

    member_info_props = schemas["MemberInfo"]["properties"]
    assert "user_id" in member_info_props, "MemberInfo 缺少字段 user_id"
