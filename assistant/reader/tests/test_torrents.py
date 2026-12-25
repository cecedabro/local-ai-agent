import pytest

from reader.torrents import describe_release, diagnose, match, rank, same_release

NOW = 1_800_000_000
OK = {"connection_status": "connected", "dl_info_speed": 0, "dl_rate_limit": 0}


def torrent(**k):
    return {
        "name": "Dune",
        "state": "stalledDL",
        "progress": 0.4,
        "dlspeed": 0,
        "num_seeds": 0,
        "num_complete": 0,
        "availability": 0.4,
        "added_on": NOW - 7200,
        "size": 8e9,
        "dl_limit": 0,
    } | k


@pytest.mark.parametrize(
    "t, transfer, tunnel, says, other",
    [
        (torrent(), OK, 50_000, "nobody is sharing the whole file", True),
        (torrent(availability=-1), OK, 50_000, "no seeders", True),
        (torrent(num_complete=12, availability=3), OK, 50_000, "none can be reached", True),
        (torrent(state="metaDL", num_complete=-1, availability=-1), OK, 50_000, "list of files", True),
        (
            torrent(state="downloading", dlspeed=20_000, num_seeds=2, num_complete=3, availability=2),
            OK,
            50_000,
            "only 2 seeders",
            True,
        ),
        (torrent(state="downloading", dlspeed=3_000_000, num_seeds=30, num_complete=90), OK, 3e6, "downloading normally", False),
        (torrent(), OK, 12, "qBittorrent itself is probably stuck", False),  # the case of 2026-12-09
        (torrent(), OK, None, "nobody is sharing", True),  # tunnel not measured
        (torrent(num_seeds=9, num_complete=9), OK | {"connection_status": "disconnected"}, 0, "look at the VPN", False),
        (torrent(added_on=NOW - 60), OK, 0, "less than 5 minutes", False),
        (torrent(state="stoppedDL"), OK, 0, "paused", False),
        (torrent(state="queuedDL"), OK, 0, "waits in line", False),
        (torrent(state="missingFiles"), OK, 0, "missing on the disk", False),
        (torrent(state="error"), OK, 0, "error", False),
        (
            torrent(state="downloading", dlspeed=95_000, num_seeds=20, num_complete=50),
            OK | {"dl_rate_limit": 100_000},
            9e4,
            "speed limit",
            False,
        ),
        (
            torrent(state="downloading", dlspeed=50_000, num_seeds=20, num_complete=50),
            OK | {"dl_info_speed": 9_000_000},
            9e6,
            "other downloads",
            False,
        ),
        (torrent(state="downloading", dlspeed=50_000, num_seeds=20, num_complete=50), OK, 6e4, "send little", False),
        (torrent(state="stalledUP", progress=1), OK, 0, "finished", False),
    ],
)
def test_diagnose(t, transfer, tunnel, says, other):
    why, helps = diagnose(t, transfer, NOW, tunnel)
    assert says in why and helps is other


def release(title, seeders, gb, quality="Bluray-1080p", rejected=False, protocol="torrent"):
    return {
        "title": title,
        "seeders": seeders,
        "leechers": 1,
        "size": gb * 1e9,
        "protocol": protocol,
        "rejected": rejected,
        "rejections": ["Not an upgrade"] if rejected else [],
        "quality": {"quality": {"name": quality}},
        "languages": [{"name": "English"}],
        "ageHours": 48,
        "indexer": "x",
    }


def test_rank():
    found = [
        release("dead", 0, 5),
        release("thin", 2, 5),
        release("big", 80, 30),
        release("good", 60, 10),
        release("refused", 500, 8, rejected=True),
        release("usenet", 99, 5, protocol="usenet"),
        release("4k", 40, 50, "Bluray-2160p"),
    ]
    assert [r["title"] for r in rank(found)] == ["4k", "good", "big", "thin", "refused"]
    assert [r["title"] for r in rank(found, "1080p", 15)] == ["good", "thin", "refused"]
    assert "Not an upgrade" in describe_release(1, found[4])


def test_match():
    films = [{"title": "Dune"}, {"title": "Dune: Part Two"}, {"title": "Heat"}]
    assert match("dune", films, "title") == [films[0]]
    assert match("dune two", films, "title") == [films[1]]
    assert match("", films, "title") == [] and match("the", films, "title") == []
    assert len(match("blue planet", [{"name": "Blue.Planet.S01E01"}, {"name": "blue planet s01e02"}], "name")) == 2


def test_same_release():
    r = {"title": "Control (2007) [1080p]", "infoHash": "ABC1"}
    assert same_release(r, "control (2007) [1080p]", "") and same_release(r, "another name", "abc1")
    assert not same_release(r, "Control (2007) [720p]", "abc2") and not same_release({"title": ""}, "", "")
