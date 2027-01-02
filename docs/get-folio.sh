#!/usr/bin/env bash
# Gets Folio's four parts and writes their settings, with secrets made on this computer.
# Run it in the folder that should hold them: bash get-folio.sh
# It never replaces a folder or a settings file that is already there.
set -euo pipefail

for part in folio folio_frontend runner lsp; do
  [ -d "$part" ] || git clone "https://github.com/Warmarth/$part.git"
done

secret() { python3 -c "import secrets; print(secrets.token_urlsafe(48))"; }
settings() {   # settings FILE: saves what it is given, unless the file exists
  if [ -e "$1" ]; then echo "kept $1"; cat > /dev/null; else (umask 077; cat > "$1"); echo "made $1"; fi
}

if [ -e folio/backend/.env ]; then
  echo "folio/backend/.env is already there, so the other settings are left alone too: they have to match it."
  exit 0
fi
sign_in=$(secret)
runner=$(secret)

settings folio/backend/.env <<END
SECRET_KEY=$(secret)
JWT_SECRET_KEY=$sign_in
GROQ_API_KEY=put-your-groq-key-here
RUNNER_URL=http://127.0.0.1:5001
RUNNER_API_KEY=$runner
KEEP_ALIVE=off
END
settings runner/.env <<END
RUNNER_API_KEY=$runner
END
settings lsp/.env <<END
PORT=4000
JWT_SECRET_KEY=$sign_in
ALLOWED_ORIGIN=http://localhost:3000,http://127.0.0.1:3000
END
settings folio_frontend/.env.local <<END
NEXT_PUBLIC_API_URL=http://127.0.0.1:5000
NEXT_PUBLIC_PLAYGROUND_WS_URL=ws://127.0.0.1:4000
END
echo "Done. For AI feedback, put your own Groq key in folio/backend/.env."
