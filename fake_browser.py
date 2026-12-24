"""For the tests only: fills in the login page of Keycloak, as a person would do in a browser."""
import html
import http.cookiejar
import re
import threading
import urllib.parse
import urllib.request

import login


def sign_in(url, user, password):
    """Open a page, log in where it sends us, and return the browser, with its cookies, and the last page."""
    browser = urllib.request.build_opener(urllib.request.HTTPSHandler(context=login.TRUST),
                                          urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    page = browser.open(url, timeout=20).read().decode()
    form = html.unescape(re.search(r'<form[^>]*action="([^"]+)"', page)[1])
    page = browser.open(form, urllib.parse.urlencode({"username": user, "password": password}).encode(), timeout=20)
    return browser, page


def person(user, password):
    return lambda url: threading.Thread(target=sign_in, args=(url, user, password), daemon=True).start()
