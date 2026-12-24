#!/usr/bin/env python3
"""Log in on the page of Keycloak, then ask Claude a question through the MCP server.
Runs where `claude` is installed.

    python ask.py "What is our margin per label?"                               as the person who logs in
    python ask.py "What is our margin per label?" --as rep_alice buyer_blue     one login after the other

/!\\ The question and the rows it returns are sent to the provider of the model.
"""
import argparse
import json
import os
import shutil
import subprocess
import tempfile
import webbrowser

import login

SYSTEM_PROMPT = ("You are the data assistant of a music company. Answer the question of a business user with the "
                 "Trino tools, briefly, in plain words. Read the schema of a view before you query it. "
                 "Give the figures you found, and say what is missing.")


def ask(tokens, question, model):
    # an empty folder: no CLAUDE.md of this PC gets into the conversation; the token goes with it
    with tempfile.TemporaryDirectory() as folder:
        config = os.path.join(folder, "mcp.json")
        with open(config, "w", encoding="utf-8") as f:
            json.dump({"mcpServers": {"trino": {"type": "http", "url": "https://localhost:8440/mcp",
                                                "headers": {"Authorization": f"Bearer {tokens['access_token']}"}}}}, f)
        done = subprocess.run(
            [shutil.which("claude"), "-p", question, "--model", model, "--no-session-persistence",
             "--output-format", "stream-json", "--verbose", "--mcp-config", config, "--strict-mcp-config",
             "--setting-sources", "", "--tools", "", "--allowedTools", "mcp__trino", "--system-prompt", SYSTEM_PROMPT],
            cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=300)
    answer, queries = None, []
    for line in done.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "result":
            answer = event.get("result")
        for block in event.get("message", {}).get("content", []) if event.get("type") == "assistant" else []:
            if block.get("type") == "tool_use" and block["name"].endswith("execute_query"):
                queries.append(" ".join(str(next(iter(block["input"].values()), "")).split()))
    return answer or f"claude failed: {(done.stderr or done.stdout)[-600:]}", queries


def open_browser(url):
    print(f"\nLog in in the browser. If it did not open: {url}", flush=True)
    webbrowser.open(url)


def main(open_page=open_browser):
    args = argparse.ArgumentParser()
    args.add_argument("question")
    args.add_argument("--as", dest="users", nargs="+", default=[""])
    args.add_argument("--model", default="sonnet")
    args = args.parse_args()
    print(f"QUESTION: {args.question}", flush=True)
    for expected in args.users:
        tokens = login.login(open_page, expected)
        user = login.username(tokens)
        if expected and user != expected:
            raise SystemExit(f"the browser is logged in as {user}, not {expected}: log out on "
                             "https://localhost:8444/realms/mesh/account, or use a private window")
        answer, queries = ask(tokens, args.question, args.model)
        print(f"\n----- {user} -----")
        for q in queries:
            print(f"  SQL  {q}")
        print(f"\n{answer}", flush=True)
        if len(args.users) > 1:
            login.logout(tokens)     # or the browser would log the next person in as this one


if __name__ == "__main__":
    main()
