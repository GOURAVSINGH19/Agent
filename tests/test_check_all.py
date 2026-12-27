import pytest

from evals import check_all, check_outcomes


@pytest.mark.parametrize(
    ("correct", "total", "expected"),
    [
        (19, 20, True),
        (18, 20, False),
        (8, 8, True),
        (7, 8, False),
        (949, 1000, False),
        (0, 0, False),
    ],
)
def test_needs_95_percent(correct, total, expected):
    assert check_all.passes(correct, total) is expected


def _check(correct, total):
    async def check():
        return correct, total

    return check


async def _broken():
    raise ConnectionError("no database")


async def test_passes_when_every_check_passes(monkeypatch, capsys):
    monkeypatch.setattr(check_all, "CHECKS", {"A": _check(8, 8), "B": _check(19, 20)})
    assert await check_all.main() is True
    assert "NOT READY" not in capsys.readouterr().out


@pytest.mark.parametrize("bad", [_check(7, 8), _broken])
async def test_one_bad_check_fails_and_the_rest_still_run(monkeypatch, capsys, bad):
    monkeypatch.setattr(check_all, "CHECKS", {"Bad": bad, "Good": _check(8, 8)})
    assert await check_all.main() is False
    out = capsys.readouterr().out
    assert "NOT READY FOR PRODUCTION" in out
    assert "8 of 8" in out


@pytest.mark.parametrize(
    ("printed", "expected"),
    [
        (b"WRONG x\r\nRESULT 17 18 0\r\n", (17, 18)),
        (b"PAID WRONGLY x\nRESULT 17 18 1\n", (0, 18)),  # one wrong payment fails everything
    ],
)
async def test_the_outcomes_are_read_from_their_own_process(monkeypatch, printed, expected):
    class Process:
        async def communicate(self):
            return printed, None

    async def start(*args, **kwargs):
        return Process()

    monkeypatch.setattr(check_outcomes.asyncio, "create_subprocess_exec", start)
    assert await check_outcomes.main() == expected


async def test_outcomes_that_did_not_finish_are_an_error(monkeypatch):
    class Process:
        async def communicate(self):
            return b"", None

    async def start(*args, **kwargs):
        return Process()

    monkeypatch.setattr(check_outcomes.asyncio, "create_subprocess_exec", start)
    with pytest.raises(RuntimeError, match="see the error above"):
        await check_outcomes.main()
