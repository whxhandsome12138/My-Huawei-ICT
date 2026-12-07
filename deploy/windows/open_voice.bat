@echo off
rem Open the voice-capable page. Microphone only works in a secure context
rem (https or localhost), so http://192.168.138.128:3000 can never use it.
rem The certificate for 127.0.0.1 is already trusted by tools\make_tls_cert.py.
start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" "https://127.0.0.1:3443/zh/newchat"