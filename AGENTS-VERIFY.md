# Verify — checks only a person can make

- Open the dashboard in your browser, click a Copy button, paste the command in a terminal, and see Claude start with that skill — 766bd58
- Run `/lean-and-mean:share` on a Vite dev server, open the public link on your phone, type the PIN, edit a file and see hot reload update the page — 6.5.0
- In a Claude Duet session, ask for a share and get the local URL, public link and PIN back — 6.5.0
- Run `/lean-and-mean:dashboard ~/src install`, log out and back in, open http://127.0.0.1:8487/ and pass a check; see the line leave `AGENTS-VERIFY.md` — 6.6.0
- In Claude Duet, add a custom connector for `https://<host>/mcp` with request header `Authorization: Bearer <token>` (the dialog needs the beta Request headers field); ask it to list projects and see `~/src` — 6.6.1
- Ask Duet to open the dashboard; follow its link in a Duet browser tab, see the page signed in, pass a check, and see the link refused a second time — 6.6.1
