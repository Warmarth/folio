# Running Folio

Folio has four parts, each in its own repository:

| Part | Repository | Local address | What it does |
| --- | --- | --- | --- |
| API | [folio](https://github.com/Warmarth/folio) | `http://127.0.0.1:5000` | Accounts, exercises, grading, reviews |
| Frontend | [folio_frontend](https://github.com/Warmarth/folio_frontend) | `http://localhost:3000` | The website |
| Runner | [runner](https://github.com/Warmarth/runner) | `http://127.0.0.1:5001` | Runs learners' code in Docker |
| LSP | [lsp](https://github.com/Warmarth/lsp) | `ws://127.0.0.1:4000` | Shows errors in the editor while typing |

The browser talks to the API and the LSP. Only the API talks to the runner.

## Settings that must match

| Value | Set in | And in |
| --- | --- | --- |
| `JWT_SECRET_KEY` | `folio/backend/.env` | `lsp/.env` |
| `RUNNER_API_KEY` | `folio/backend/.env` | `runner/.env` |

Make each secret with:

```sh
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## Get everything in one go (Linux and macOS)

The runner's repository is private, so first sign in to GitHub on this computer with `gh auth login`
and `gh auth setup-git`. Then, in an
empty folder:

```sh
curl -fsSLO https://raw.githubusercontent.com/Warmarth/folio/main/docs/get-folio.sh
bash get-folio.sh
```

It downloads the four parts and writes the settings below for you, with secrets made on your computer. Then go to
[Start everything](#start-everything).

On Linux, Docker must work without `sudo`, or the runner cannot use it. If `docker ps` says "permission denied", run
`sudo usermod -aG docker $USER`, then sign out of the computer and in again. That gives your account full control over
the computer through Docker, so do it only on your own machine.

## Settings files

`folio/backend/.env`

```env
SECRET_KEY=first-secret
JWT_SECRET_KEY=second-secret
GROQ_API_KEY=your-groq-api-key
RUNNER_URL=http://127.0.0.1:5001
RUNNER_API_KEY=third-secret
```

`runner/.env`

```env
RUNNER_API_KEY=third-secret
```

`lsp/.env`

```env
PORT=4000
JWT_SECRET_KEY=second-secret
ALLOWED_ORIGIN=http://localhost:3000,http://127.0.0.1:3000
```

`folio_frontend/.env.local`

```env
NEXT_PUBLIC_API_URL=http://127.0.0.1:5000
NEXT_PUBLIC_PLAYGROUND_WS_URL=ws://127.0.0.1:4000
```

## Use Ollama instead of Groq (optional)

On your own computer, [Ollama](https://ollama.com) can write the AI feedback, so testing uses no Groq calls.

1. See which models you have with `ollama list`. If the list is empty, `ollama pull llama3.2` gets one; it is a
   download of a few GB.
2. Add the model's name, exactly as the list shows it, to `folio/backend/.env`:

   ```env
   OLLAMA_MODEL=llama3.2
   ```

3. Restart the API.

`GROQ_API_KEY` is then not needed. To go back to Groq, remove the line and restart. Add `OLLAMA_URL` only if Ollama is
not at `http://127.0.0.1:11434`.

Small models are slower and judge less well than Groq's, so don't measure Folio's marking by them. Tests still decide
whether code passes. The live site on Render always uses Groq, even if `OLLAMA_MODEL` is set there.

## Start everything

You need Python 3.13, Node.js 24, and Docker running. Go checks in the editor also need Go and
`gopls` (`go install golang.org/x/tools/gopls@latest`), or run the LSP with its Dockerfile, which
includes both.

Use one terminal for each part, starting in the folder that holds the four repositories:

```sh
# 1. Runner. The first start downloads the Docker images; wait for "Images and Go build cache ready".
cd runner
npm start

# 2. LSP
cd lsp
npm ci
npm start

# 3. API
cd folio/backend
python3 -m venv .venv
. .venv/bin/activate          # on Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py

# 4. Frontend
cd folio_frontend
npm install
npm run dev
```

If the API runs in Docker instead, `127.0.0.1` means the container itself. With Docker Desktop, use
`RUNNER_URL=http://host.docker.internal:5001`.

## Check that it works

1. In the `runner` folder, `node check.js` should end with "All checks passed".
2. Log in and open Playground. The dot next to the language should turn green.
3. Press Run. The output should appear.
4. Submit an exercise that has tests. The Results tab should show each test.

## If something is wrong

| What you see | Likely cause |
| --- | --- |
| "Code runner is not configured" | `RUNNER_URL` or `RUNNER_API_KEY` is missing from the API |
| "Code runner is unavailable" | The runner or Docker is not running, the address is wrong, or the keys don't match |
| AI feedback is missing, or "evaluation failed", with Ollama | The API's terminal says why: Ollama is not running, the model's name is wrong, or the model is too slow |
| "Session not accepted" in the editor | `JWT_SECRET_KEY` differs between the API and the LSP, or `ALLOWED_ORIGIN` doesn't list your site |
| "Error checking isn't set up" in the editor | `NEXT_PUBLIC_PLAYGROUND_WS_URL` is missing; restart or rebuild the frontend after adding it |

## Putting it online

- **Runner:** needs a server where you control Docker, such as a VPS. Run it directly on that server,
  not inside a container. It should accept connections only from the API, and over HTTPS, because the
  API key is sent with every request.
- **LSP:** any host that runs Docker images and supports WebSockets. Browsers block `ws://` on an HTTPS
  site, so the address must start with `wss://`. Set `ALLOWED_ORIGIN` to the live site's address.
- **Frontend:** `NEXT_PUBLIC_` values are fixed when the site is built, so redeploy after changing them.
- **Order:** deploy the runner before the API, so grading gets the runner's higher limit and waiting line.
