"""The move to this computer with the emailed 6-digit code. A stand-in
server answers here; nothing goes over the network and no real key,
code or server key is used."""
import pytest
import requests

from app import licence_server as ls
from app import license as license_mod
from test_freemium import tk_root  # noqa: F401
from test_shop_licence import SHOP_KEY, _b64u, _keys, make_token

MASKED = "h***@c***.com"
RIGHT = "246810"  # made up for the tests


class FakeServer:
    """One key, active on another computer; the move needs the code."""

    def __init__(self):
        self.calls = []
        self.holder = "other"   # "other", "here" or None (a place is free)
        self.tries = 5
        self.code_alive = False
        self.asks_code = True   # False = a server that never asks
        self.override = {}      # path -> answer or exception, for one kind of fault

    def __call__(self, path, body):
        self.calls.append((path, dict(body)))
        ans = self.override.get(path)
        if isinstance(ans, Exception):
            raise ans
        if ans is not None:
            return ans
        return getattr(self, path.rsplit("/", 1)[1])(body)

    def movecode(self, body):
        if self.holder != "other":
            return 200, {"ok": True, "needed": False}
        self.code_alive, self.tries = True, 5
        return 200, {"ok": True, "to": MASKED}

    def activate(self, body):
        if self.holder != "other":
            self.holder = "here"
            return 200, {"token": make_token(), "how": "new"}
        if not body.get("move"):
            return 409, {"error": "seats", "message": "old sentence", "can_move": True, "moves_left": 2}
        if not self.asks_code:
            self.holder = "here"
            return 200, {"token": make_token(), "how": "moved"}
        if "code" not in body:
            return 409, {"error": "code_needed", "message": "Ask for the code by email first, then type it here."}
        if not self.code_alive:
            return 403, {"error": "code_dead", "message": "Ask for a new code."}
        if body["code"] != RIGHT:
            self.tries -= 1
            if self.tries <= 0:
                self.code_alive = False
                return 403, {"error": "code_dead", "message": "Too many wrong codes. Ask for a new code."}
            return 403, {"error": "code_wrong", "message": "That code is not right.", "tries_left": self.tries}
        self.holder, self.code_alive = "here", False
        return 200, {"token": make_token(), "how": "moved"}


@pytest.fixture
def server(tmp_path, monkeypatch):
    d = tmp_path / "app_data"
    d.mkdir()
    monkeypatch.setattr(license_mod, "app_data_dir", lambda: d)
    monkeypatch.setattr(ls, "PUBLIC_KEY_B64", _b64u(_keys()[2]))
    s = FakeServer()
    monkeypatch.setattr(license_mod, "_shop_call", s)
    return s


def _pro():
    return license_mod.status()["plan"] == "pro"


def _base():
    return {"key": SHOP_KEY, "mid": license_mod.get_machine_fingerprint(),
            "platform": "windows", "product": "carmenresizer"}


def _err(server, path, status, **data):
    server.override[path] = (status, data)


# --- the licence code -------------------------------------------------------

def test_first_activation_is_key_only(server):
    server.holder = None
    license_mod.activate(SHOP_KEY)
    assert server.calls == [("/api/activate", dict(_base(), caps=["movecode"]))]
    assert _pro()


def test_the_whole_move_question_code_request_right_code(server):
    with pytest.raises(license_mod.MoveQuestion) as q:
        license_mod.activate(SHOP_KEY)
    assert "Moves left in 12 months: 2 of 3." in str(q.value)
    with pytest.raises(license_mod.CodeNeeded):
        license_mod.activate(SHOP_KEY, move=True)
    assert not _pro()
    assert license_mod.request_move_code(f"  {SHOP_KEY} ") == MASKED
    license_mod.activate(SHOP_KEY, move=True, code=RIGHT)
    assert _pro()
    assert server.calls[1] == ("/api/activate", dict(_base(), move=True, caps=["movecode"]))
    assert server.calls[2] == ("/api/movecode", _base())
    assert server.calls[3] == ("/api/activate", dict(_base(), move=True, caps=["movecode"], code=RIGHT))


@pytest.mark.parametrize("typed", ["246 810", " 246810 ", "246-810", "2 4 6 8 1 0\n"])
def test_a_code_pasted_with_spaces_is_taken(server, typed):
    license_mod.request_move_code(SHOP_KEY)
    license_mod.activate(SHOP_KEY, move=True, code=typed)
    assert server.calls[-1][1]["code"] == RIGHT and _pro()


@pytest.mark.parametrize("typed, line", [
    ("", ls.CODE_EMPTY), ("   ", ls.CODE_EMPTY),
    ("abcdef", ls.CODE_NOT_SIX), ("24681O", ls.CODE_NOT_SIX), ("2468101", ls.CODE_NOT_SIX),
    ("24681", ls.CODE_NOT_SIX), ("246810; drop", ls.CODE_NOT_SIX), ("２４６８１０", ls.CODE_NOT_SIX),
    ("9" * 5000, ls.CODE_NOT_SIX),
])
def test_a_bad_code_is_refused_before_any_call(server, typed, line):
    with pytest.raises(license_mod.MoveCodeError) as e:
        license_mod.activate(SHOP_KEY, move=True, code=typed)
    assert str(e.value) == line and not e.value.stops and not e.value.clear
    assert server.calls == [] and not _pro()


def test_wrong_code_says_the_tries_left_and_the_box_stays(server):
    license_mod.request_move_code(SHOP_KEY)
    with pytest.raises(license_mod.MoveCodeError) as e:
        license_mod.activate(SHOP_KEY, move=True, code="111111")
    assert str(e.value) == "That code is not right. Check the email and type it again. Tries left: 4."
    assert not e.value.stops and not e.value.clear and not _pro()
    license_mod.activate(SHOP_KEY, move=True, code=RIGHT)
    assert _pro()


def test_too_many_wrong_codes_then_a_new_code_works(server):
    license_mod.request_move_code(SHOP_KEY)
    for _ in range(4):
        with pytest.raises(license_mod.MoveCodeError):
            license_mod.activate(SHOP_KEY, move=True, code="111111")
    with pytest.raises(license_mod.MoveCodeError) as e:
        license_mod.activate(SHOP_KEY, move=True, code="111111")
    assert str(e.value) == 'This code no longer works. Press "Send the code again" for a new code.'
    assert e.value.clear and not e.value.stops
    with pytest.raises(license_mod.MoveCodeError):  # the right code is dead too
        license_mod.activate(SHOP_KEY, move=True, code=RIGHT)
    assert license_mod.request_move_code(SHOP_KEY) == MASKED
    license_mod.activate(SHOP_KEY, move=True, code=RIGHT)
    assert _pro()


def test_expired_code(server):
    _err(server, "/api/activate", 403, error="code_dead", message="This code has run out (24 hours). Ask for a new code.")
    with pytest.raises(license_mod.MoveCodeError) as e:
        license_mod.activate(SHOP_KEY, move=True, code=RIGHT)
    assert str(e.value) == ls.MOVE_CODE_DEAD and e.value.clear


@pytest.mark.parametrize("status, data, line, stops", [
    (429, {"error": "rate", "message": "Too many tries. Wait an hour."}, ls.MOVE_CODE_RATE, False),
    (423, {"error": "locked", "message": "x"}, ls.MOVE_CODE_LOCKED, True),
    (423, {"message": "x"}, ls.MOVE_CODE_LOCKED, True),
    (503, {"error": "mail", "message": "The code could not be emailed."},
     "The code could not be emailed. Write to hello@captainmunar.com.", False),
    (503, {"error": "mail"}, "The email with the code could not be sent. Write to hello@captainmunar.com.", False),
    (503, {"error": "busy", "message": "The licence server is busy. Try again in a minute."},
     "The licence server is busy. Try again in a minute.", False),
    (500, {"error": "server", "message": "Server error. Try again later."}, "Server error. Try again later.", False),
    (502, {}, ls.MOVE_CODE_OFFLINE, False),          # a proxy's error page, not the server
    (200, {}, ls.MOVE_CODE_OFFLINE, False),          # a hotel login page
    (200, {"ok": True, "to": 5}, ls.MOVE_CODE_OFFLINE, False),
    (409, {"error": "moves", "message": "This licence was moved 3 times in the last 12 months. "
           "To move it again, write to hello@captainmunar.com with your key.", "moves_left": 0},
     ls.MOVES_USED, True),
    (409, {"error": "seats", "can_move": False, "moves_left": 0, "message": "old"}, ls.MOVES_USED, True),
    (403, {"error": "revoked", "message": "This licence is no longer active."}, "This licence is no longer active.", True),
    (404, {"error": "key", "message": "This licence key is not valid for this product."},
     "This licence key is not valid for this product.", True),
])
def test_one_plain_line_for_each_answer_when_asking_and_when_moving(server, status, data, line, stops):
    for path, call in (("/api/movecode", lambda: license_mod.request_move_code(SHOP_KEY)),
                       ("/api/activate", lambda: license_mod.activate(SHOP_KEY, move=True, code=RIGHT))):
        server.override = {path: (status, dict(data))}
        with pytest.raises(license_mod.MoveCodeError) as e:
            call()
        assert str(e.value) == line, path
        assert e.value.stops is stops, path
    assert not _pro()


@pytest.mark.parametrize("fault", [requests.ConnectionError("no line"), TimeoutError("20 s"),
                                    OSError("network is down")])
def test_no_internet_while_asking_and_while_moving(server, fault):
    server.override = {"/api/movecode": fault, "/api/activate": fault}
    for call in (lambda: license_mod.request_move_code(SHOP_KEY),
                 lambda: license_mod.activate(SHOP_KEY, move=True, code=RIGHT)):
        with pytest.raises(license_mod.MoveCodeError) as e:
            call()
        assert str(e.value) == ("No connection to the licence server. Try again when you are online. "
                                "Nothing changes on the other computer.")
        assert not e.value.stops
    assert not _pro()


def test_a_server_that_never_asks_for_a_code_moves_as_before(server):
    server.asks_code = False
    license_mod.activate(SHOP_KEY, move=True)
    assert _pro() and [p for p, _ in server.calls] == ["/api/activate"]


def test_no_code_needed_gives_none(server):
    server.holder = None
    assert license_mod.request_move_code(SHOP_KEY) is None


def test_a_token_for_another_computer_in_the_answer_is_not_taken(server):
    _err(server, "/api/activate", 200, token=make_token(mid="f" * 64))
    with pytest.raises(license_mod.MoveCodeError):
        license_mod.activate(SHOP_KEY, move=True, code=RIGHT)
    assert not _pro()


def test_the_texts_of_the_code_box():
    text = ls.code_text(MASKED, license_mod.PRO_NAME)
    assert text == ("We sent a 6-digit code to h***@c***.com, the email address used for the purchase. "
                    "Type it here. It is good for 24 hours. Not in your inbox? Look under Updates, "
                    'Promotions or Spam. The subject is "Your code to move Carmen Resizer Pro".')
    for line in (text, ls.CODE_EMPTY, ls.CODE_NOT_SIX, ls.MOVE_CODE_LOCKED, ls.MOVE_CODE_RATE,
                 ls.MOVE_CODE_OFFLINE, ls.MOVE_CODE_DEAD, ls.MOVE_CODE_WRONG, ls.CODE_SENT_AGAIN):
        assert "—" not in line and "simply" not in line.lower()


# --- the code box of the licence screen ---------------------------------------

@pytest.fixture
def box(server, tk_root, monkeypatch):
    """The licence window with the code box open, as after "Move it here".
    Background threads run on the spot."""
    from app.gui import dialogs

    class Now:
        def __init__(self, target, args=(), daemon=None):
            self._run = lambda: target(*args)

        def start(self):
            self._run()

    monkeypatch.setattr(dialogs.threading, "Thread", Now)
    monkeypatch.setattr(dialogs._Dialog, "show", lambda self: None)
    monkeypatch.setattr(license_mod, "status", lambda now=None: {"plan": "free", "trial_days_left": 0})
    boxes = []
    real = dialogs.CodeDialog
    monkeypatch.setattr(dialogs, "CodeDialog", lambda *a, **k: boxes.append(real(*a, **k)) or boxes[-1])
    done = []
    lic = dialogs.LicenceDialog(tk_root, key=SHOP_KEY)
    monkeypatch.setattr(lic, "_done", lambda: done.append(True))
    lic._activate(move=True)
    lic.ui.drain()
    return lic, boxes, done


def _has_pro():
    return license_mod.has_valid_local_activation()


def test_code_box_opens_with_the_address_and_the_subject(box):
    lic, boxes, done = box
    assert len(boxes) == 1 and not done
    text = boxes[0].text_lbl.cget("text")
    assert MASKED in text and '"Your code to move Carmen Resizer Pro"' in text and "Spam" in text
    assert boxes[0].move_btn.cget("text") == "Move the licence"
    assert boxes[0].again_btn.cget("text") == "Send the code again"


def test_code_box_bad_then_wrong_then_right(box):
    lic, boxes, done = box
    b = boxes[0]
    for typed, line in (("", ls.CODE_EMPTY), ("12345", ls.CODE_NOT_SIX), ("abc123", ls.CODE_NOT_SIX),
                        ("111111", "That code is not right. Check the email and type it again. Tries left: 4.")):
        b.code_var.set(typed)
        b._move()
        b.ui.drain()
        assert b.status_lbl.cget("text") == line
        assert str(b.move_btn.cget("state")) == "normal" and not done
    b.code_var.set(" 246 810 ")
    b._move()
    b.ui.drain()
    assert done == [True] and _has_pro()


def test_code_box_send_again_and_a_locked_key_leaves_only_cancel(box, server):
    lic, boxes, done = box
    b = boxes[0]
    b.code_var.set("1")
    b._again()
    b.ui.drain()
    assert b.status_lbl.cget("text") == ls.CODE_SENT_AGAIN and b.code_var.get() == ""
    _err(server, "/api/movecode", 423, error="locked", message="x")
    b._again()
    b.ui.drain()
    assert b.status_lbl.cget("text") == ls.MOVE_CODE_LOCKED
    assert [str(w.cget("state")) for w in (b.move_btn, b.again_btn, b.cancel_btn)] == ["disabled", "disabled", "normal"]
    closed = []
    b._closed_cb = lambda: closed.append(True)
    b._close()
    assert closed == [True] and not done and not _has_pro()


def test_code_box_no_code_needed_just_activates(box, server):
    lic, boxes, done = box
    server.holder = None  # freed on the old computer in the meantime
    boxes[0]._again()
    boxes[0].ui.drain()
    assert done == [True] and _has_pro()


def test_too_many_requests_when_asking_for_the_code_shows_in_the_licence_window(server, tk_root, monkeypatch):
    from app.gui import dialogs
    monkeypatch.setattr(dialogs._Dialog, "show", lambda self: None)
    monkeypatch.setattr(license_mod, "status", lambda now=None: {"plan": "free", "trial_days_left": 0})
    _err(server, "/api/movecode", 429, error="rate", message="Too many tries. Wait an hour.")
    lic = dialogs.LicenceDialog(tk_root, key=SHOP_KEY)
    lic._worker(SHOP_KEY, True)
    lic.ui.drain()
    assert lic.status_lbl.cget("text") == ls.MOVE_CODE_RATE
    assert str(lic.activate_btn.cget("state")) == "normal"
    lic.destroy()


def test_post_notes_the_servers_time_and_never_trusts_a_date_in_the_body(monkeypatch):
    class Answer:
        status_code = 200

        def __init__(self, headers, body):
            self.headers, self._body = headers, body

        def json(self):
            if self._body is None:
                raise ValueError("not JSON")
            return self._body

    answers = []
    monkeypatch.setattr(requests, "post", lambda url, json, timeout: answers.pop(0))
    answers.append(Answer({"date": "Mon, 01 Mar 2027 00:00:00 GMT"}, {"status": "ok", "_date": 1}))
    assert ls.post("/api/check", {}) == (200, {"status": "ok", "_date": 1803859200})
    answers.append(Answer({}, {"status": "ok", "_date": 1}))
    assert ls.post("/api/check", {}) == (200, {"status": "ok"})
    answers.append(Answer({"date": "not a date"}, None))
    assert ls.post("/api/check", {}) == (200, {})
    answers.append(Answer({"date": "Mon, 01 Mar 2027 00:00:00 GMT"}, ["a list"]))
    assert ls.post("/api/check", {}) == (200, {"_date": 1803859200})


def test_damaged_activation_file_does_not_block_activation(tmp_path, monkeypatch):
    """A licence file with bytes that are not UTF-8, or JSON that is not an
    object, reads as no record, so a new activation can still be saved."""
    lic = license_mod
    f = tmp_path / "activation.json"
    monkeypatch.setattr(lic, "_activation_file", lambda: f)
    for bad in (b"\xff\xfe\x00bad", b"[1]", b"\"text\""):
        f.write_bytes(bad)
        assert lic._load_activation() is None
        assert lic.has_valid_local_activation() is False
        lic._save_activation("KEY-1", "fp")
        assert lic._load_activation()["license_key"] == "KEY-1"
