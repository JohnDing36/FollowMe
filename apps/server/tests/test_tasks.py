from conftest import decode, request


def test_create_and_list_tasks(app):
    created = request(app, "POST", "/api/tasks",
                      body={"title": "核对三月运费差异", "detail": "与承运商对账", "due": "2026-12-15"})

    assert created.status == 201
    task_id = decode(created)["id"]

    listing = decode(request(app, "GET", "/api/tasks", query={"status": "open"}))
    assert listing["count"] == 1
    task = listing["tasks"][0]
    assert task["id"] == task_id
    assert task["title"] == "核对三月运费差异"
    assert task["status"] == "open"


def test_complete_task_moves_it_out_of_the_open_list(app):
    task_id = decode(request(app, "POST", "/api/tasks", body={"title": "补全空行"}))["id"]

    done = request(app, "POST", f"/api/tasks/{task_id}/done")
    assert done.status == 200
    assert decode(done)["status"] == "done"

    assert decode(request(app, "GET", "/api/tasks", query={"status": "open"}))["count"] == 0
    assert decode(request(app, "GET", "/api/tasks", query={"status": "done"}))["count"] == 1


def test_completing_twice_reports_not_found(app):
    task_id = decode(request(app, "POST", "/api/tasks", body={"title": "只做一次"}))["id"]
    request(app, "POST", f"/api/tasks/{task_id}/done")

    again = request(app, "POST", f"/api/tasks/{task_id}/done")

    assert again.status == 404
    assert decode(again)["error"]["code"] == "TASK_NOT_FOUND"


def test_task_title_is_required(app):
    response = request(app, "POST", "/api/tasks", body={"title": " "})

    assert response.status == 400
    assert decode(response)["error"]["code"] == "TITLE_REQUIRED"


def test_invalid_status_filter_is_rejected(app):
    response = request(app, "GET", "/api/tasks", query={"status": "archived"})

    assert response.status == 400
    assert decode(response)["error"]["code"] == "STATUS_INVALID"


def test_stats_reflect_written_rows(app):
    request(app, "POST", "/api/chat", body={"message": "统计一下"})
    request(app, "POST", "/api/tasks", body={"title": "跟进"})

    stats = decode(request(app, "GET", "/api/overview"))["stats"]

    assert stats["sessions"] == 1
    assert stats["messages"] == 2
    assert stats["tasks_open"] == 1
    assert stats["tasks_done"] == 0
