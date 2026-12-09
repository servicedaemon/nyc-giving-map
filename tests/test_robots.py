import httpx

from givingmap.robots import RobotsCache

PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731


def client(rules: dict[str, httpx.Response], seen: list):
    def handler(request):
        seen.append(str(request.url))
        return rules.get(request.url.host, httpx.Response(404))
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_missing_robots_file_allows_everything():
    robots = RobotsCache(client({}, []), "NYCGivingMap", resolve=PUBLIC)
    assert robots.check("https://church.example/drive") == "allowed"


def test_a_disallow_rule_is_followed():
    rules = {"blocked.example": httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")}
    robots = RobotsCache(client(rules, []), "NYCGivingMap", resolve=PUBLIC)
    assert robots.check("https://blocked.example/private/drive") == "disallowed"
    assert robots.check("https://blocked.example/events/drive") == "allowed"


def test_a_server_error_means_unreachable():
    robots = RobotsCache(client({"down.example": httpx.Response(503)}, []), "NYCGivingMap", resolve=PUBLIC)
    assert robots.check("https://down.example/drive") == "unreachable"


def test_one_request_per_site():
    seen = []
    robots = RobotsCache(client({}, seen), "NYCGivingMap", resolve=PUBLIC)
    robots.check("https://church.example/a")
    robots.check("https://church.example/b")
    assert seen == ["https://church.example/robots.txt"]


def test_a_robots_redirect_to_a_private_address_is_not_followed():
    seen = []
    rules = {"hop.example": httpx.Response(301, headers={"Location": "http://10.0.0.1/robots.txt"})}
    robots = RobotsCache(client(rules, seen), "NYCGivingMap", resolve=PUBLIC)
    assert robots.check("https://hop.example/drive") == "unreachable"
    assert seen == ["https://hop.example/robots.txt"]
