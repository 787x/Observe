"""Password-only local installation check. No public URL or NAS required."""
import requests
import smoke_config as smoke


def main():
    origin = smoke.private()
    with requests.Session() as client:
        client.headers.update(Origin=origin)

        def api(path, **body):
            response = client.request("POST" if body else "GET", origin + "/api/" + path,
                                      json=body or None, timeout=30, allow_redirects=False)
            response.raise_for_status()
            return response.json()

        assert client.get(origin + "/", timeout=10).status_code == 200
        assert client.get(origin + "/api/dashboard", timeout=10).status_code == 401
        client.headers["X-Session"] = api("login", password=smoke.password())["token"]
        try:
            for path, field in [
                ("dashboard", "projects"), ("home", "shortcuts"),
                ("monitor/data", "devices"), ("services", "items"),
                ("execution?p=1", "nodes"), ("flows?p=1", "flows"),
                ("mcp-admin?p=1", "tools"),
            ]:
                result = api(path)
                assert field in result, (path, list(result))
                if path == "monitor/data":
                    assert result["data"]["ecs"]["ok"], "Local sample unavailable"
                print(path, "PASS")
        finally:
            api("action", op="logout")
        assert client.get(origin + "/api/dashboard", timeout=10).status_code == 401
        print("logout PASS")


if __name__ == "__main__":
    main()
