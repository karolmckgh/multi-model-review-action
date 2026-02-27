# 🤖 Multi-Model Code Review Action

A reusable GitHub Action that reviews pull requests using **multiple AI models in parallel** via the [GitHub Copilot SDK](https://docs.github.com/en/copilot), then synthesizes findings into a **consensus table** posted as a PR comment.

> **No external API keys needed** — all models are accessed through GitHub Copilot subscriptions.

---

## ⚠️ Prerequisites: Copilot PAT Token

This action requires a **GitHub Personal Access Token (PAT)** from an account with an active **GitHub Copilot subscription**.

### 1. Create the PAT

1. Go to **[github.com/settings/tokens](https://github.com/settings/tokens)**
2. Click **Generate new token (classic)**
3. Select the **`copilot`** scope
4. Set an expiration and click **Generate token**
5. **Copy the token** — you won't see it again

### 2. Add it as a repository secret

1. Go to your repo → **Settings** → **Secrets and variables** → **Actions**
2. Click **New repository secret**
3. Name: **`COPILOT_GITHUB_TOKEN`**
4. Value: paste the PAT from step 1
5. Click **Add secret**

### 3. Use it in the workflow

```yaml
- uses: your-org/multi-model-review-action@v1
  with:
    copilot-token: ${{ secrets.COPILOT_GITHUB_TOKEN }}
```

> 💡 Each model call consumes **premium requests** from the token owner's Copilot plan. See [Premium Request Usage](#-copilot-premium-request-usage) for details.

---

## ✨ Features

- **Multi-model consensus** — each PR is reviewed independently by 3+ AI models; findings are grouped and compared
- **Parallel execution** — all models run concurrently for fast results
- **Configurable models** — pick any combination of Copilot-supported models
- **Per-contributor PAT tokens** — each contributor's reviews use their own Copilot quota
- **Diff chunking** — large PRs are automatically split by file boundaries
- **Retry with backoff** — transient model failures are retried automatically
- **Customizable focus** — review for security, bugs, performance, error-handling, or all
- **Output capture** — access raw findings JSON and rendered markdown from downstream steps

---

## 🚀 Quick Start

Add this to `.github/workflows/code-review.yml`:

```yaml
name: Multi-Model Code Review

on:
  pull_request:
    types: [opened, synchronize]

permissions:
  pull-requests: write
  contents: read

jobs:
  review:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: your-org/multi-model-review-action@v1
        with:
          copilot-token: ${{ secrets.COPILOT_GITHUB_TOKEN }}
```

That's it! The action will review every PR with GPT-5.3 Codex, Claude Sonnet 4.6, and Gemini 3.1 Pro by default.

---

## ⚙️ Inputs

| Input | Default | Description |
|-------|---------|-------------|
| `models` | `{"GPT-5.3 Codex":"gpt-5.3-codex","Claude Sonnet 4.6":"claude-sonnet-4.6","Gemini 3.1 Pro":"gemini-3.1-pro"}` | JSON object mapping display names → Copilot model IDs |
| `synthesizer-model` | `gpt-5.3-codex` | Model used to merge findings into the consensus table |
| `max-diff-size` | `30000` | Max characters per diff chunk (larger diffs split by file) |
| `review-focus` | `all` | Comma-separated: `security`, `bugs`, `performance`, `error-handling`, `all` |
| `custom-prompt` | `""` | Override the review prompt entirely (ignores `review-focus`) |
| `copilot-token` | **(required)** | GitHub PAT with `copilot` scope — see [Prerequisites](#%EF%B8%8F-prerequisites-copilot-pat-token) |
| `copilot-token-map` | `{}` | JSON: `{"username": "SECRET_NAME"}` for per-contributor tokens |
| `max-retries` | `2` | Retries per model on transient failures (exponential backoff) |
| `post-comment` | `true` | Post the review as a PR comment |

## 📤 Outputs

| Output | Description |
|--------|-------------|
| `review-body` | Full markdown review (useful when `post-comment: false`) |
| `findings-json` | Raw JSON findings from all models |

---

## 🔑 Per-Contributor PATs (Optional, Recommended for Teams)

#### Step 1 — Each contributor creates a PAT

1. Go to [github.com/settings/tokens](https://github.com/settings/tokens)
2. Click **Generate new token (classic)** or **Fine-grained token**
3. For classic tokens: select the `copilot` scope
4. For fine-grained tokens: enable **Copilot** permissions
5. Copy the token

#### Step 2 — Add tokens as repository/org secrets

Use the naming convention `COPILOT_PAT_<USERNAME>` (uppercase, hyphens → underscores):

| GitHub username | Secret name |
|----------------|-------------|
| `octocat` | `COPILOT_PAT_OCTOCAT` |
| `mona-lisa` | `COPILOT_PAT_MONA_LISA` |
| `dev-jane` | `COPILOT_PAT_DEV_JANE` |

#### Step 3 — Configure the workflow

**Automatic resolution (convention-based):**

The action automatically looks for `COPILOT_PAT_<ACTOR>` based on who opened the PR. You just need to pass the right secret dynamically:

```yaml
- uses: your-org/multi-model-review-action@v1
  with:
    # The action resolves the contributor's secret name automatically.
    # Pass all contributor tokens and the fallback:
    copilot-token: ${{ secrets.COPILOT_GITHUB_TOKEN }}
    copilot-token-map: |
      {
        "octocat": "COPILOT_PAT_OCTOCAT",
        "mona-lisa": "COPILOT_PAT_MONA_LISA"
      }
```

**How resolution works:**

```
PR opened by "octocat"
  → Check copilot-token-map for "octocat" → found "COPILOT_PAT_OCTOCAT"
  → Use that secret's value as the Copilot token

PR opened by "new-hire"
  → Check copilot-token-map → not found
  → Try convention: COPILOT_PAT_NEW_HIRE
  → If that secret exists → use it
  → Otherwise → fall back to copilot-token
```

> **Note:** GitHub Actions cannot dynamically resolve secret names at runtime. You must pass all potential secrets explicitly. The `copilot-token-map` tells the action _which_ secret name corresponds to each user, but the secrets themselves must be available in the workflow context.

#### Full example with dynamic secret passing

```yaml
name: Multi-Model Code Review

on:
  pull_request:
    types: [opened, synchronize]

permissions:
  pull-requests: write
  contents: read

jobs:
  review:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: your-org/multi-model-review-action@v1
        env:
          # Make per-contributor secrets available
          COPILOT_PAT_OCTOCAT: ${{ secrets.COPILOT_PAT_OCTOCAT }}
          COPILOT_PAT_MONA_LISA: ${{ secrets.COPILOT_PAT_MONA_LISA }}
        with:
          copilot-token: ${{ secrets.COPILOT_GITHUB_TOKEN }}
          copilot-token-map: |
            {
              "octocat": "COPILOT_PAT_OCTOCAT",
              "mona-lisa": "COPILOT_PAT_MONA_LISA"
            }
```

---

## 💰 Copilot Premium Request Usage

### What are premium requests?

GitHub Copilot plans include a monthly allowance of **premium requests** — API calls to advanced AI models. Each model call made by this action counts against the token owner's premium request budget.

### How many requests does a review use?

Each review run makes:
- **N model calls** for the review phase (where N = number of models × number of diff chunks)
- **1 model call** for the synthesis phase

For a typical PR with a small diff (under 30K characters) and 3 models:
- **3 review calls** (one per model, parallel) + **1 synthesis call** = **4 premium requests**

For a large PR split into 3 chunks with 3 models:
- **9 review calls** + **1 synthesis** = **10 premium requests**

### Cost by model

Different models consume different numbers of premium requests per call. Check [GitHub's pricing docs](https://docs.github.com/en/copilot/managing-copilot/managing-github-copilot-in-your-organization/managing-the-copilot-subscription-for-your-organization/about-billing-for-github-copilot) for current rates. Generally:

| Model tier | Premium requests per call |
|------------|--------------------------|
| Standard (GPT-5.3 Codex, Gemini 3.1 Pro) | 1× |
| Premium (Claude Sonnet 4.6) | Higher multiplier |

### Tips to manage usage

1. **Use per-contributor tokens** — spreads usage across team members
2. **Reduce models** — use 2 models instead of 3 for smaller teams
3. **Increase `max-diff-size`** — fewer chunks = fewer calls (but models may miss details)
4. **Skip trivial PRs** — add path filters to your workflow:

```yaml
on:
  pull_request:
    types: [opened, synchronize]
    paths:
      - 'src/**'
      - '!**/*.md'
      - '!**/*.txt'
```

---

## 🎨 Customization Examples

### Security-only review with 2 models

```yaml
- uses: your-org/multi-model-review-action@v1
  with:
    copilot-token: ${{ secrets.COPILOT_GITHUB_TOKEN }}
    models: '{"GPT-5.3 Codex": "gpt-5.3-codex", "Claude Sonnet 4.6": "claude-sonnet-4.6"}'
    review-focus: security
```

### Custom prompt

```yaml
- uses: your-org/multi-model-review-action@v1
  with:
    copilot-token: ${{ secrets.COPILOT_GITHUB_TOKEN }}
    custom-prompt: |
      You are reviewing a Kubernetes manifest change.
      Check for:
      1. Security context issues (running as root, privilege escalation)
      2. Resource limits missing
      3. Deprecated API versions
      Return findings as a JSON array with title, severity, details, file fields.
      Return ONLY the JSON array.
```

### Generate review without posting (use in downstream steps)

```yaml
- uses: your-org/multi-model-review-action@v1
  id: review
  with:
    copilot-token: ${{ secrets.COPILOT_GITHUB_TOKEN }}
    post-comment: "false"

- name: Use review output
  run: |
    echo "Review body:"
    echo "${{ steps.review.outputs.review-body }}"
```

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────┐
│                  GitHub Actions                      │
│                                                      │
│  ┌──────────┐    ┌────────────────────────────────┐ │
│  │ PR Event │───▶│  multi-model-review-action      │ │
│  └──────────┘    │                                  │ │
│                  │  1. Resolve contributor PAT       │ │
│                  │  2. Fetch PR diff (gh CLI)        │ │
│                  │  3. Chunk diff if needed          │ │
│                  │                                   │ │
│                  │  4. Parallel model reviews:       │ │
│                  │     ┌───────────────┐             │ │
│                  │     │GPT-5.3 Codex  │──┐          │ │
│                  │     └───────────────┘  │          │ │
│                  │     ┌───────────────┐  │ Copilot  │ │
│                  │     │Claude Sonnet  ││──────────┐ │ │
│                  │     └───────────────┘│          │ │ │
│                  │     ┌───────────────┐│          ▼ │ │
│                  │     │Gemini 3.1 Pro │┘     ┌──────┤ │
│                  │     └───────────────┘      │Copilot│ │
│                  │                            │  API  │ │
│                  │  5. Synthesize consensus    └──────┤ │
│                  │  6. Post PR comment               │ │
│                  └────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────┘
```

---

## 📋 Output Example

The action posts a comment like this on your PR:

### 🤖 Multi-Model Code Review

| Finding | GPT-5.3 Codex | Claude Sonnet 4.6 | Gemini 3.1 Pro | Consensus |
|---------|---------------|-------------------|----------------|-----------|
| SQL injection in user query | 🔴 Critical | 🔴 Critical | 🟠 High | ✅ 3/3 — **Block merge** |
| Missing rate limiting on /api/login | 🟡 Medium | 🟡 Medium | ⚪ Not found | ⚠️ 2/3 — **Flag for review** |
| Unused import in utils.py | 🟢 Low | ⚪ Not found | ⚪ Not found | ❌ 1/3 — **Likely noise** |

---

## 📝 License

MIT — see [LICENSE](./LICENSE).
