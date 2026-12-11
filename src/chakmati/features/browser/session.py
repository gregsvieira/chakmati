"""A real, visible Chrome driven with Playwright (the `browser` extra).

Playwright talks to the Chrome that is already installed (`channel="chrome"`), so there is no driver to match to the
browser's version and nothing extra to download. The profile is a folder of its own, never the person's everyday one:
no saved logins or history are reachable, and a Chrome that is already open does not get in the way."""

import asyncio
import functools
import ipaddress
import json
import os
import re
import socket
import sys
import time
from dataclasses import dataclass
from urllib.parse import urlparse

from chakmati.shared.extras import missing_message

VIEWPORT = {"width": 1280, "height": 800}
MAX_TEXT = 4500
MAX_ELEMENTS = 60

# Marks what can be clicked or typed into with a number and returns a compact description of the page.
# What holds a secret: every password field, any field the agent typed a secret into (marked when it was typed), and any field that says it is a password
# by its name, autocomplete or label: a page may turn the field into plain text with the "show" eye, or build a new one when it does.
SECRET_SELECTOR = ", ".join([
    "input[type=password]", "[data-chk-secret]", "input[autocomplete=one-time-code]",
    "input[autocomplete*=password i]", "input[name*=pass i]", "input[id*=pass i]",
    "input[aria-label*=password i]", "input[aria-label*=senha i]", "input[placeholder*=password i]", "input[placeholder*=senha i]",
    "input[aria-label*=contrase i]", "input[placeholder*=contrase i]", "input[name*=senha i]", "input[id*=senha i]", "input[name*=pwd i]", "input[id*=pwd i]",
])
# Words that name a password in a label, a placeholder or an aria-label (the label of a floating-label field is a <label>, not an attribute).
PASSWORD_WORDS = r"\b(?:senha|password|passwort|passcode|contrase[nñ]a|mot de passe|mdp|pwd)\b"

_SNAPSHOT_JS = """
(max) => {
  const SECRET = __SECRET__;
  const PW_WORDS = new RegExp(__PW_WORDS__, 'i');
  document.querySelectorAll('[data-ck]').forEach((e) => e.removeAttribute('data-ck'));
  const cands = [];
  const sel = 'a[href],button,input:not([type=hidden]),textarea,select,[role=button],[role=link],[role=textbox],[role=radio],[role=checkbox],[role=option],[role=tab],[contenteditable=true],label,[onclick],[tabindex]:not([tabindex="-1"])';
  // things made of plain boxes that act as buttons (size pickers, "add" buttons): the pointer cursor says they are clickable, only for what is on the screen
  const extra = Array.from(document.querySelectorAll('div,span,li,p,img')).filter((e) => { const r = e.getBoundingClientRect(); return r.width >= 8 && r.height >= 8 && r.top < innerHeight && r.bottom > 0 && r.left < innerWidth && r.right > 0 && getComputedStyle(e).cursor === 'pointer' && !e.parentElement.closest('a[href],button,[role=button],[role=link]') && !(e.parentElement && getComputedStyle(e.parentElement).cursor === 'pointer') && (e.innerText || '').length < 60; });
  for (const found of new Set([...document.querySelectorAll(sel), ...extra])) {
    // a custom checkbox hides the real input (a few pixels, or none): its label is what is on the screen and what gets clicked
    const tiny = found.matches('input[type=checkbox],input[type=radio]') && (found.getBoundingClientRect().width < 8 || found.getBoundingClientRect().height < 8);
    const el = tiny ? ((found.labels && found.labels[0]) || found.closest('label') || found.parentElement || found) : found;
    const r = el.getBoundingClientRect();
    if (r.width < 8 || r.height < 8 || r.bottom < 0 || r.top > innerHeight * 3 || r.right < 0 || r.left > innerWidth) continue;
    // something else on top of it (a closed menu, a hidden panel, an overlay): a click would never land, so do not offer it
    if (r.top >= 0 && r.top < innerHeight) {
      const hit = document.elementFromPoint(Math.min(r.left + r.width / 2, innerWidth - 1), Math.min(r.top + r.height / 2, innerHeight - 1));
      if (!hit || !(el.contains(hit) || hit.contains(el))) continue;
    }
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none') continue;
    if (el.checkVisibility && !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;   // faded out or hidden by an ancestor
    // banners, pop-ups and floating panels (not the page itself): the model is told to leave them alone unless it has to close one
    let overlay = false;
    const structural = el.matches('input,textarea,select') || !!el.closest('form,header,nav,[role=search],[role=banner]');  // a search box or menu in a sticky bar is the page itself
    for (let a = el; a && a !== document.body; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (!structural && (cs.position === 'fixed' || cs.position === 'sticky') && a.getBoundingClientRect().height < innerHeight * 0.6) { overlay = true; break; }
      if (!structural && a.matches('[role=dialog],[aria-modal=true],[class*=banner i],[class*=promo i],[class*=popup i],[class*=cookie i],[id*=banner i],[id*=promo i],[id*=cookie i]')) { overlay = true; break; }
    }
    // what is read first: the page body on the screen, then the menus and footers on the screen, then what is below (the model sees only `max` of them)
    const inView = r.top < innerHeight && r.bottom > 0;
    const chrome = !!el.closest('header,nav,footer,[role=banner],[role=navigation],[role=contentinfo]');
    const rank = (inView ? (overlay ? 2 : chrome ? 1 : 0) : 3 + (chrome ? 1 : 0));   // banners on the screen still come before what is below: they have to be closable
    const own = found.labels && found.labels[0] ? found.labels[0].innerText : '';
    // a password, or a field a secret was typed into (the eye turns it into text), or one that any site makes look like one: its value is never read.
    // Beyond the markup: the words of its own label (a floating label is a <label>), and text boxes the CSS paints as dots (-webkit-text-security).
    const textual = found.matches('input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]):not([type=hidden]):not([type=file]),textarea');
    const ownLabel = textual ? [found.getAttribute('aria-label'), found.placeholder, found.labels && found.labels[0] ? found.labels[0].innerText : ''].join(' ') : '';
    const dots = textual && ((getComputedStyle(found).webkitTextSecurity || getComputedStyle(found).textSecurity || 'none') !== 'none');
    const secretBox = el.matches(SECRET) || found.matches(SECRET) || (textual && (PW_WORDS.test(ownLabel) || dots));
    if (secretBox && textual) found.setAttribute('data-chk-secret', '1');   // from now on every picture paints it over, whatever the page does to it
    const label = (el.getAttribute('aria-label') || el.innerText || (secretBox ? '' : el.value) || own || (found.type === 'checkbox' || found.type === 'radio' ? (el.innerText || (found.parentElement ? found.parentElement.innerText : '')) : '') || el.placeholder || (() => { const d = el.querySelector('svg[aria-label],img[alt],[aria-label]'); return d ? (d.getAttribute('aria-label') || d.getAttribute('alt') || '') : ''; })() || el.getAttribute('title') || el.getAttribute('name') || '').trim().replace(/\\s+/g, ' ').slice(0, 80);
    cands.push({ el, rank, order: cands.length, tag: found.tagName.toLowerCase(), type: found.getAttribute('type') || '', label, secret: secretBox, overlay, cls: String((el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className) || '').slice(0, 80) });
  }
  cands.sort((x, y) => x.rank - y.rank || x.order - y.order);
  const out = cands.slice(0, max).map((c, i) => { c.el.setAttribute('data-ck', String(i + 1)); return { id: i + 1, tag: c.tag, type: c.type, label: c.label, secret: c.secret, overlay: c.overlay, cls: c.cls, empty: ('value' in c.el && c.tag !== 'button') ? !c.el.value : null }; });
  return { elements: out, text: (document.body ? document.body.innerText : '').replace(/\\s+/g, ' ').trim() };
}
""".replace("__SECRET__", json.dumps(SECRET_SELECTOR)).replace("__PW_WORDS__", json.dumps(PASSWORD_WORDS))


@dataclass(frozen=True)
class Snapshot:
    url: str
    title: str
    text: str
    elements: list[dict]


class BrowserError(Exception):
    pass


_LOCAL_SUFFIXES = (".local", ".internal", ".lan", ".home", ".localdomain", ".corp", ".intranet", ".home.arpa", ".localhost")


def _address(host: str):
    """The IP address a host name stands for when it is written as one in any of the old ways (127.1, 2130706433, 0x7f000001, 0177.0.0.1,
    [::ffff:127.0.0.1]), or None for an ordinary name."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        try:
            ip = ipaddress.IPv4Address(socket.inet_aton(host))   # the shorthand forms browsers still accept
        except (OSError, ValueError):
            return None
    return ip.ipv4_mapped if getattr(ip, "ipv4_mapped", None) else ip


def check_navigable(url: str) -> str:
    """Only http(s) pages on the public internet: never a local file, the engine itself, or the home network. The address is judged by what it
    IS (every way of writing an IP, IPv6, mapped IPv4), not by how it starts. A name that a DNS server points at a private address is not caught here."""
    if "://" not in url and re.match(r"^[a-z][a-z0-9+.-]*:(?!\d)", url.strip(), re.IGNORECASE):  # javascript:, data:, mailto: ...
        raise BrowserError("só abro endereços http(s)")
    try:
        parsed = urlparse(url if "://" in url else f"https://{url}")
        host = (parsed.hostname or "").lower().rstrip(".")
    except ValueError:
        raise BrowserError("só abro endereços http(s)") from None
    if parsed.scheme not in {"http", "https"} or not host:
        raise BrowserError("só abro endereços http(s)")
    if parsed.username is not None or parsed.password is not None:
        raise BrowserError("não abro endereços com usuário e senha embutidos")
    if host == "localhost" or host.endswith(_LOCAL_SUFFIXES) or "." not in host and _address(host) is None and ":" not in host:
        raise BrowserError("não abro endereços locais ou da rede da casa")
    ip = _address(host)
    if ip is not None and not ip.is_global:
        raise BrowserError("não abro endereços locais ou da rede da casa")
    return parsed.geturl()


# --- names that DNS points at a private address (rebinding, or a name made to look public) ------------------------------------------------
RESOLVE_TIMEOUT = 3.0
_RESOLVED: dict[str, tuple[float, bool]] = {}   # host -> (when, every address is public)
RESOLVE_TTL = 60.0


async def _getaddrinfo(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


async def check_resolved(url: str, resolver=_getaddrinfo, now=time.monotonic) -> str:
    """`check_navigable`, and for a name (not an IP) also what DNS says: ONE private, loopback or link-local answer refuses it. A name that does not
    resolve is let through (the browser fails on its own). The verdict is kept for a minute per host, so a page with many requests costs one lookup."""
    checked = check_navigable(url)
    host = (urlparse(checked).hostname or "").lower().rstrip(".")
    if _address(host) is not None:   # already judged as an address
        return checked
    seen = _RESOLVED.get(host)
    if seen is not None and now() - seen[0] < RESOLVE_TTL:
        public = seen[1]
    else:
        try:
            answers = await asyncio.wait_for(resolver(host), RESOLVE_TIMEOUT)
        except (OSError, asyncio.TimeoutError, UnicodeError):
            return checked
        addresses = [_address(a.split("%")[0]) for a in answers]
        public = all(a is not None and a.is_global for a in addresses)
        _RESOLVED[host] = (now(), public)
    if not public:
        raise BrowserError("esse endereço aponta para uma máquina local ou da rede da casa: não abro")
    return checked


async def request_allowed(url: str, resolver=_getaddrinfo) -> bool:
    """Every request a page makes (the page itself, a redirect, a frame, a script, an image) is judged like an address the agent opens, so a public page
    cannot send the browser to the engine, to OpenWA or to the house network from inside. data:, blob: and about: stay (they reach nothing)."""
    if url.split(":", 1)[0].lower() in {"data", "blob", "about"}:
        return True
    try:
        await check_resolved(url, resolver)
    except BrowserError:
        return False
    return True


def _closed_error(exc: Exception) -> bool:
    text = str(exc)
    return any(m in text for m in ("has been closed", "Target closed", "Target page, context or browser", "Browser closed", "Connection closed"))


def _guarded(method):
    """A page operation that survives its window going away: the person closing the window they were shown, or the window being swapped for a visible one.
    It waits for a swap in progress, brings the browser back (without a window) at the page it was on, and tries once more."""
    @functools.wraps(method)
    async def wrapper(self, *args, **kwargs):
        await self._ready.wait()
        await self._alive()
        try:
            result = await method(self, *args, **kwargs)
        except Exception as exc:
            if not (self._gone or _closed_error(exc)):
                raise
            await self._ready.wait()
            await self._relaunch()
            result = await method(self, *args, **kwargs)
        self._last_url = self._here()   # where to come back to if the window goes away now
        return result
    return wrapper


async def open_profile_window(profile_dir: str, url: str) -> bool:
    """A plain Chrome window on the browser agent's own profile (its logins and cookies), at an address: for when the job is over and the person
    wants to look, or to log out. Only http(s) addresses; macOS only. If a window of that profile is already open the new one joins it."""
    if sys.platform != "darwin":
        return False
    try:
        url = check_navigable(url)
    except BrowserError:
        url = "https://www.google.com/"
    # The agent's Chrome (Playwright) keeps the profile's cookies under a throwaway key (--use-mock-keychain, --password-store=basic). A Chrome started
    # without them looks for the real macOS Keychain key, cannot read those cookies, throws them away and starts logged out: the session would be lost.
    proc = await asyncio.create_subprocess_exec("open", "-na", "Google Chrome", "--args", "--use-mock-keychain", "--password-store=basic",
                                                f"--user-data-dir={os.path.expanduser(profile_dir)}", url,
                                                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    return await proc.wait() == 0


class PlaywrightSession:
    def __init__(self, profile_dir: str, headless: bool = False):
        self._profile = os.path.expanduser(profile_dir)
        self._headless = headless
        self._pw = None
        self._context = None
        self._page = None
        self._code_box = None
        self._last_url = ""
        self._gone = False       # the browser went away without us closing it (the person closed its window)
        self._closing = False    # we are closing it ourselves
        self._ready = asyncio.Event()   # cleared while the browser is swapped for another window
        self._ready.set()
        self._swap = asyncio.Lock()

    async def start(self) -> None:
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise BrowserError(missing_message("browser", "The browser agent")) from exc
        self._pw = await async_playwright().start()
        try:
            self._context = await self._pw.chromium.launch_persistent_context(
                self._profile, channel="chrome", headless=self._headless, viewport=VIEWPORT,
            )  # no stealth flags or user-agent changes: a site that asks for a human check gets a stop, not a workaround
        except Exception as exc:
            await self._pw.stop()
            if "ProcessSingleton" in str(exc) or "profile is already in use" in str(exc):   # another Chrome holds the profile: the person is told what to close, not to install Chrome
                raise BrowserError("O Chrome do Chakmati já está aberto numa janela. Feche essa janela (⌘Q) e peça de novo.") from exc
            raise BrowserError(f"não consegui abrir o Chrome (ele precisa estar instalado): {exc}") from exc
        self._closing = self._gone = False
        self._context.on("close", self._on_closed)
        await self._context.route("**/*", self._guard)   # before any page exists: everything the browser asks for passes through request_allowed
        self._page = self._context.pages[0] if self._context.pages else await self._context.new_page()

    @staticmethod
    async def _guard(route) -> None:
        if await request_allowed(route.request.url):
            await route.continue_()
        else:
            await route.abort("blockedbyclient")

    @property
    def visible(self) -> bool:
        return not self._headless

    def _on_closed(self) -> None:
        if not self._closing:
            self._gone = True   # the person closed the window: the next step brings the browser back, without a window

    def _here(self) -> str:
        try:
            url = self._page.url if self._page is not None else ""
        except Exception:
            url = ""
        return url if url and url != "about:blank" else self._last_url

    async def _alive(self) -> None:
        """Before a step: the browser (or its only tab) may be gone because the person closed it."""
        if self._context is None:
            return
        if self._gone:
            await self._relaunch()
            return
        if self._page is not None and not self._page.is_closed():
            self._last_url = self._here()
            return
        open_pages = [pg for pg in self._context.pages if not pg.is_closed()]
        if open_pages:
            self._page = open_pages[-1]
            return
        self._page = await self._context.new_page()
        if self._last_url:
            await self._page.goto(self._last_url, wait_until="domcontentloaded", timeout=30_000)
            await self._settle()

    async def _relaunch(self) -> None:
        """The browser is gone: the same profile (cookies and all) comes back with no window, at the page it was on."""
        async with self._swap:
            if not self._gone:
                return
            url = self._last_url
            try:
                if self._pw is not None:
                    await self._pw.stop()
            except Exception:
                pass
            self._context = self._pw = self._page = None
            self._headless = True
            await self.start()
            if url:
                await self._page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                await self._settle()

    async def _swap_window(self, visible: bool) -> None:
        self._ready.clear()
        try:
            async with self._swap:
                url = self._here()
                await self.close()
                self._headless = not visible
                await self.start()
                if url:
                    await self._page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                    await self._settle()
                if visible:
                    await self._page.bring_to_front()
        finally:
            self._ready.set()

    async def reopen_visible(self) -> None:
        """Closes the browser and opens the same profile (cookies and all) in a window the person can see, at the same page: for a human check
        that only a person can pass. The Chakmati does not try to pass it."""
        await self._swap_window(True)

    async def open_window(self) -> None:
        """The person asked to see the browser: a window with the same profile and page. Closing that window does not stop anything: the next step
        brings the browser back without a window."""
        if self.visible and not self._gone and self._context is not None and self._page is not None and not self._page.is_closed():
            await self._page.bring_to_front()
            return
        await self._swap_window(True)

    async def close(self) -> None:
        self._closing = True
        try:
            if self._context is not None:
                await self._context.close()
        except Exception:
            pass   # already closed by the person
        try:
            if self._pw is not None:
                await self._pw.stop()
        finally:
            self._context = self._pw = self._page = None

    @_guarded
    async def goto(self, url: str) -> None:
        await self._page.goto(await check_resolved(url), wait_until="domcontentloaded", timeout=30_000)
        await self._settle()

    @_guarded
    async def back(self) -> None:
        await self._page.go_back(wait_until="domcontentloaded", timeout=15_000)
        await self._settle()

    async def _settle(self, navigating: bool = False) -> None:
        if navigating:  # a click or Enter starts a navigation a moment later: without this the address and picture are the old page's
            await self._page.wait_for_timeout(700)
            try:
                await self._page.wait_for_load_state("domcontentloaded", timeout=8_000)
            except Exception:
                pass
        try:
            await self._page.wait_for_load_state("networkidle", timeout=4_000)
        except Exception:
            pass  # pages that never go quiet are fine: what is on screen now is what we use

    @_guarded
    async def click(self, ident: int) -> None:
        await self._page.locator(f'[data-ck="{int(ident)}"]').first.click(timeout=4_000)
        await self._settle(navigating=True)

    @_guarded
    async def type(self, ident: int, text: str, submit: bool, secret: bool = False) -> None:
        box = self._page.locator(f'[data-ck="{int(ident)}"]').first
        if (await box.get_attribute("type") or "").lower() == "password" and not secret:
            raise BrowserError("uma senha só é digitada se você me der: eu pergunto na conversa")
        if secret:  # marked before it is filled: from then on no picture shows it and the model never reads it, even if the page shows the text
            await box.evaluate("e => e.setAttribute('data-chk-secret', '1')")
        await box.fill(text, timeout=8_000)
        if submit:
            await box.press("Enter")
            await self._settle(navigating=True)

    @_guarded
    async def attach_file(self, ident: int, path: str) -> None:
        """Presses the numbered element (an attach or image icon) and gives the file chooser it opens the file at `path`."""
        box = self._page.locator(f'[data-ck="{int(ident)}"]').first
        try:
            async with self._page.expect_file_chooser(timeout=6_000) as opened:
                await box.click(timeout=4_000)
            chooser = await opened.value
            await chooser.set_files(path)
        except Exception:
            # the page keeps a hidden file input and opens it its own way: the file goes straight to it
            inputs = self._page.locator("input[type=file]")
            if await inputs.count() == 0:
                raise
            await inputs.last.set_input_files(path)
        await self._settle(navigating=True)

    _CODE_BOXES = ('input[autocomplete="one-time-code"]', 'input[name*="code" i]', 'input[id*="code" i]', 'input[aria-label*="code" i]', 'input[aria-label*="código" i]',
                   'input[placeholder*="code" i]', 'input[placeholder*="código" i]', 'input[inputmode="numeric"]', 'input[type="tel"]', 'input[type="text"]', "input:not([type])")

    @_guarded
    async def fill_code(self, code: str) -> bool:
        """Types a verification code into the box of the page, found in the page itself (the snapshot may not list it). It is marked as a secret first."""
        for selector in self._CODE_BOXES:
            box = self._page.locator(f"{selector}:visible")
            if await box.count():
                first = box.first
                await first.evaluate("e => e.setAttribute('data-chk-secret', '1')")
                await first.fill(code, timeout=8_000)
                self._code_box = first
                return True
        return False

    @_guarded
    async def submit_code(self) -> None:
        """Sends the code: the Continue / Confirm button when there is one, otherwise Enter in the box."""
        names = re.compile(r"^\s*(?:continue|continuar|confirm\w*|verify|verificar|submit|enviar|next|avan[çc]ar)\s*$", re.IGNORECASE)
        for finder in (self._page.get_by_role("button", name=names), self._page.get_by_text(names)):
            if await finder.count():
                await finder.first.click(timeout=4_000)
                await self._settle(navigating=True)
                return
        await self._code_box.press("Enter")
        await self._settle(navigating=True)

    @_guarded
    async def scroll(self, down: bool) -> None:
        await self._page.mouse.wheel(0, 700 if down else -700)
        await self._page.wait_for_timeout(300)

    def _follow(self) -> None:
        """A check solved by the person may open (or move to) another tab: what is read and shown is the newest one that is still open."""
        open_pages = [pg for pg in (self._context.pages if self._context else []) if not pg.is_closed()]
        if open_pages and self._page not in open_pages:
            self._page = open_pages[-1]
        elif len(open_pages) > 1 and self._page is not open_pages[-1] and self._page.url in ("", "about:blank"):
            self._page = open_pages[-1]

    @_guarded
    async def snapshot(self) -> Snapshot:
        self._follow()
        # shops redirect and reload after the first load: a page that changes under our feet is waited for and read again
        for attempt in range(4):
            try:
                data = await self._page.evaluate(_SNAPSHOT_JS, MAX_ELEMENTS)
                return Snapshot(self._page.url, await self._page.title(), data["text"][:MAX_TEXT], data["elements"])
            except Exception as exc:
                if attempt == 3 or not any(m in str(exc) for m in ("context was destroyed", "navigat", "Target closed")):
                    raise
                await self._settle(navigating=True)

    @_guarded
    async def screenshot(self) -> bytes:
        # secret fields are painted over: the picture is kept on disk and shown in the panel, and a password must not be in it (not even when the page shows it as text)
        return await self._page.screenshot(type="jpeg", quality=60, mask=[self._page.locator(SECRET_SELECTOR)], mask_color="#1c1c1c")
