"""
Multi-Model Code Review — Powered by GitHub Copilot SDK

Sends the PR diff to multiple Copilot models in parallel, then a synthesizer
model merges findings into a consensus table posted as a PR comment.

All models are accessed through GitHub Copilot subscriptions — no external
API keys needed. Each model call consumes premium requests from the token
owner's Copilot plan.
"""

import asyncio
import json
import os
import subprocess
import sys
import textwrap

from copilot import CopilotClient, PermissionHandler

# ── Config (from action inputs / environment) ──────────────────────────────

PR_NUMBER = os.environ["PR_NUMBER"]
REPO = os.environ["REPO"]

MODELS: dict[str, str] = json.loads(
    os.environ.get("INPUT_MODELS", '{"GPT-5.3 Codex":"gpt-5.3-codex","Claude Sonnet 4.6":"claude-sonnet-4.6","Gemini 3.1 Pro":"gemini-3.1-pro"}')
)
SYNTHESIZER_MODEL = os.environ.get("INPUT_SYNTHESIZER_MODEL", "gpt-5.3-codex")
MAX_DIFF_SIZE = int(os.environ.get("INPUT_MAX_DIFF_SIZE", "30000"))
MAX_RETRIES = int(os.environ.get("INPUT_MAX_RETRIES", "2"))
SESSION_TIMEOUT = int(os.environ.get("INPUT_SESSION_TIMEOUT", "300"))
REVIEW_FOCUS = os.environ.get("INPUT_REVIEW_FOCUS", "all")
CUSTOM_PROMPT = os.environ.get("INPUT_CUSTOM_PROMPT", "")
POST_COMMENT = os.environ.get("INPUT_POST_COMMENT", "true").lower() == "true"


# ── Prompt builder ──────────────────────────────────────────────────────────

FOCUS_AREAS = {
    "security": "Security vulnerabilities (injection, XSS, auth bypass, secrets exposure, SSRF)",
    "bugs": "Bugs, logic errors, race conditions, off-by-one errors",
    "performance": "Performance issues (N+1 queries, unnecessary allocations, blocking calls)",
    "error-handling": "Missing error handling, uncaught exceptions, insufficient input validation",
}


def build_review_prompt() -> str:
    """Build the review prompt from focus areas or custom override."""
    if CUSTOM_PROMPT:
        return CUSTOM_PROMPT

    if REVIEW_FOCUS == "all":
        areas = FOCUS_AREAS.values()
    else:
        keys = [k.strip() for k in REVIEW_FOCUS.split(",")]
        areas = [FOCUS_AREAS[k] for k in keys if k in FOCUS_AREAS]
        if not areas:
            areas = FOCUS_AREAS.values()

    numbered = "\n".join(f"{i}. {a}" for i, a in enumerate(areas, 1))

    return textwrap.dedent(f"""\
        You are a senior code reviewer. Analyze this pull request diff for:
        {numbered}

        Return your findings as a JSON array. Each finding must have:
        - "title": short description (max 10 words)
        - "severity": "critical", "high", "medium", or "low"
        - "details": one-sentence explanation
        - "file": affected file path (or "general" if not file-specific)
        - "line": approximate line number if applicable (or null)

        If no issues found, return an empty array: []
        Return ONLY the JSON array — no markdown, no explanation.""")


# ── Helpers ─────────────────────────────────────────────────────────────────

def get_pr_diff() -> str:
    """Fetch PR diff via gh CLI."""
    result = subprocess.run(
        ["gh", "pr", "diff", str(PR_NUMBER), "--repo", REPO],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Failed to get PR diff: {result.stderr}")
    return result.stdout


def split_diff_by_file(diff: str) -> list[str]:
    """Split a unified diff into per-file chunks."""
    chunks: list[str] = []
    current: list[str] = []
    for line in diff.splitlines(keepends=True):
        if line.startswith("diff --git") and current:
            chunks.append("".join(current))
            current = []
        current.append(line)
    if current:
        chunks.append("".join(current))
    return chunks


def chunk_diff(diff: str, max_size: int) -> list[str]:
    """Split diff into chunks that fit within max_size.

    First splits by file boundaries. If a single file diff exceeds max_size,
    it is truncated with a notice.
    """
    if len(diff) <= max_size:
        return [diff]

    file_chunks = split_diff_by_file(diff)
    result: list[str] = []
    current_batch: list[str] = []
    current_size = 0

    for fc in file_chunks:
        if len(fc) > max_size:
            # Flush current batch
            if current_batch:
                result.append("".join(current_batch))
                current_batch = []
                current_size = 0
            truncated = fc[:max_size] + "\n... [truncated — file too large] ...\n"
            result.append(truncated)
        elif current_size + len(fc) > max_size:
            result.append("".join(current_batch))
            current_batch = [fc]
            current_size = len(fc)
        else:
            current_batch.append(fc)
            current_size += len(fc)

    if current_batch:
        result.append("".join(current_batch))

    return result


def post_pr_comment(body: str):
    """Post a comment on the PR via gh CLI."""
    subprocess.run(
        ["gh", "pr", "comment", str(PR_NUMBER), "--repo", REPO, "--body", body],
        check=True,
    )


def parse_json_findings(content: str) -> list:
    """Extract JSON array from model response, handling markdown fences and surrounding text."""
    text = content.strip()

    # Strip markdown code fences
    if "```" in text:
        lines = text.split("\n")
        inside = False
        extracted: list[str] = []
        for line in lines:
            if line.strip().startswith("```"):
                inside = not inside
                continue
            if inside:
                extracted.append(line)
        if extracted:
            text = "\n".join(extracted).strip()

    # Try direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Find the first [ ... ] block
    start = text.find("[")
    end = text.rfind("]")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            pass

    raise json.JSONDecodeError("No valid JSON array found", text, 0)


def set_output(name: str, value: str):
    """Write a value to $GITHUB_OUTPUT."""
    output_file = os.environ.get("GITHUB_OUTPUT")
    if output_file:
        with open(output_file, "a") as f:
            # Use delimiter for multiline values
            delimiter = "EOF_DELIMITER"
            f.write(f"{name}<<{delimiter}\n{value}\n{delimiter}\n")


# ── Core ────────────────────────────────────────────────────────────────────

async def review_with_model(
    client: CopilotClient,
    model_name: str,
    model_id: str,
    diff_chunks: list[str],
    prompt: str,
) -> list:
    """Review all diff chunks with one model, retrying on failure."""
    print(f"  🤖 {model_name} ({model_id})...")
    all_findings: list = []

    for chunk_idx, chunk in enumerate(diff_chunks):
        chunk_label = f"chunk {chunk_idx + 1}/{len(diff_chunks)}" if len(diff_chunks) > 1 else "full diff"
        last_error = None

        for attempt in range(1, MAX_RETRIES + 2):  # +2 because range is exclusive and attempt 1 is the first try
            try:
                session = await client.create_session({
                    "model": model_id,
                    "on_permission_request": PermissionHandler.approve_all,
                })
                response = await session.send_and_wait(
                    {"prompt": f"{prompt}\n\n---\n\nPR Diff ({chunk_label}):\n\n{chunk}"},
                    timeout=SESSION_TIMEOUT,
                )
                findings = parse_json_findings(response.data.content)
                all_findings.extend(findings)
                break
            except json.JSONDecodeError:
                last_error = "non-JSON response"
                if attempt <= MAX_RETRIES:
                    wait = 2 ** attempt
                    print(f"    ⚠️  {model_name} ({chunk_label}): parse error, retrying in {wait}s...")
                    await asyncio.sleep(wait)
            except Exception as e:
                last_error = str(e)[:200]
                if attempt <= MAX_RETRIES:
                    wait = 2 ** attempt
                    print(f"    ⚠️  {model_name} ({chunk_label}): {e}, retrying in {wait}s...")
                    await asyncio.sleep(wait)

        else:
            # All retries exhausted
            print(f"    ❌ {model_name} ({chunk_label}): failed after {MAX_RETRIES + 1} attempts")
            all_findings.append({
                "title": f"{model_name} review failed ({chunk_label})",
                "severity": "low",
                "details": f"Error: {last_error}",
                "file": "general",
                "line": None,
            })

    print(f"  ✅ {model_name}: {len(all_findings)} finding(s)")
    return all_findings


async def synthesize_table(client: CopilotClient, all_findings: dict[str, list]) -> str:
    """Use a Copilot model to merge findings into a consensus markdown table."""
    model_names = list(all_findings.keys())
    model_headers = " | ".join(model_names)
    separators = " | ".join(["--------"] * len(model_names))

    findings_text = "\n\n".join(
        f"**{name}:**\n```json\n{json.dumps(findings, indent=2)}\n```"
        for name, findings in all_findings.items()
    )

    prompt = textwrap.dedent(f"""\
        You received code review findings from {len(model_names)} different AI models.
        Build a consensus markdown table merging all findings.

        Rules:
        - Group findings that describe the same issue (even if worded differently) into ONE row.
        - For each model column: show severity emoji if detected, or '⚪ Not found' if missed.
        - Severity emojis: 🔴 Critical, 🟠 High, 🟡 Medium, 🟢 Low
        - The Finding column MUST include the file path and line number (if available) in the format: `file.py:L42`
        - Consensus column:
          - {len(model_names)}/{len(model_names)} + critical/high → "✅ {len(model_names)}/{len(model_names)} — **Block merge**"
          - {len(model_names)}/{len(model_names)} + medium/low → "✅ {len(model_names)}/{len(model_names)} — **Fix recommended**"
          - 2+ models but not all → "⚠️ N/{len(model_names)} — **Flag for review**"
          - 1/{len(model_names)} → "❌ 1/{len(model_names)} — **Likely noise**"

        Output this EXACT format:

        ### 🤖 Multi-Model Code Review

        | Finding | {model_headers} | Consensus |
        |---------|{separators}|-----------|
        | **Short title** `file.py:L42` | ... | ... |

        After the table, add this section for findings with consensus 2/3 or higher:

        ### 🛠️ Fix with GitHub Copilot

        You can ask GitHub Copilot to fix these issues. Open **Copilot Chat** in your IDE or click the Copilot icon on this PR and paste:

        > @workspace Fix the following issues found in this PR:
        > 1. [first finding title] in [file:line]
        > 2. [second finding title] in [file:line]
        > ... (only include findings with 2/{len(model_names)} or higher consensus)

        Or fix them individually by clicking on a file in the **Files changed** tab, selecting the problematic lines, and using **Copilot > Fix**.

        Then add:

        <details><summary>📋 How to read this table</summary>

        Each finding was independently evaluated by {len(model_names)} AI models.
        - **{len(model_names)}/{len(model_names)} agreement** on critical/high severity → PR should not be merged until fixed
        - **2+ model agreement** → Worth investigating before merge
        - **1/{len(model_names)} detection** → Likely a false positive, safe to ignore

        </details>

        ---
        *Powered by [Multi-Model Review Action](https://github.com/multi-model-review-action) — Copilot SDK Consensus Review*

        Here are the raw findings:

        {findings_text}""")

    session = await client.create_session({
        "model": SYNTHESIZER_MODEL,
        "on_permission_request": PermissionHandler.approve_all,
    })
    response = await session.send_and_wait({"prompt": prompt}, timeout=SESSION_TIMEOUT)
    return response.data.content


# ── Main ────────────────────────────────────────────────────────────────────

async def main() -> int:
    model_count = len(MODELS)
    print(f"🔍 Multi-Model Code Review for PR #{PR_NUMBER}")
    print(f"   Repo: {REPO}")
    print(f"   Models ({model_count}): {', '.join(MODELS.keys())}")
    print(f"   Synthesizer: {SYNTHESIZER_MODEL}")
    print(f"   Focus: {REVIEW_FOCUS}")
    print(f"   Max diff size per chunk: {MAX_DIFF_SIZE:,} chars")
    print(f"   Max retries: {MAX_RETRIES}")
    token_source = os.environ.get("TOKEN_SOURCE", "unknown")
    print(f"   Token source: {token_source}")
    print()

    # Pre-flight: check that a Copilot token is configured
    copilot_token = os.environ.get("COPILOT_GITHUB_TOKEN", "")
    if not copilot_token:
        print("❌ ERROR: COPILOT_GITHUB_TOKEN is not set.")
        print("   Please add a Copilot PAT as a repository secret.")
        print("   See README.md for setup instructions.")
        return 1

    # Get PR diff
    diff = get_pr_diff()
    if not diff.strip():
        print("⚠️  No diff found — skipping review.")
        return 0
    print(f"📄 Diff size: {len(diff):,} characters")

    # Chunk diff if needed
    diff_chunks = chunk_diff(diff, MAX_DIFF_SIZE)
    if len(diff_chunks) > 1:
        print(f"📦 Diff split into {len(diff_chunks)} chunks")
    print()

    # Build prompt
    prompt = build_review_prompt()

    # Start Copilot SDK client
    client = CopilotClient()
    await client.start()

    try:
        # Phase 1: Parallel independent reviews
        print("Phase 1: Independent model reviews (parallel)")
        tasks = [
            review_with_model(client, name, model_id, diff_chunks, prompt)
            for name, model_id in MODELS.items()
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        all_findings: dict[str, list] = {}
        for (name, _), result in zip(MODELS.items(), results):
            if isinstance(result, Exception):
                print(f"  ❌ {name}: unhandled exception: {result}")
                all_findings[name] = [{
                    "title": f"{name} crashed",
                    "severity": "low",
                    "details": str(result)[:200],
                    "file": "general",
                    "line": None,
                }]
            else:
                all_findings[name] = result
        print()

        # Set raw findings output
        set_output("findings-json", json.dumps(all_findings, indent=2))

        # Phase 2: Consensus synthesis
        total = sum(len(f) for f in all_findings.values())
        if total == 0:
            table = (
                "### ✅ Multi-Model Code Review\n\n"
                f"All {model_count} models found **no issues** in this PR. Looking good! 🎉\n\n"
                "---\n"
                "*Powered by [Multi-Model Review Action](https://github.com/multi-model-review-action) — Copilot SDK Consensus Review*"
            )
        else:
            print(f"Phase 2: Consensus synthesis ({total} total findings)")
            table = await synthesize_table(client, all_findings)
        print()

        # Set review body output
        set_output("review-body", table)

        # Post comment
        if POST_COMMENT:
            print("💬 Posting PR comment...")
            post_pr_comment(table)
            print("✅ Done! Review posted to PR.\n")
        else:
            print("📋 Review generated (post-comment disabled).\n")

    finally:
        await client.stop()

    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
