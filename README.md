# Circuit DNA
Run: `pip install -r requirements.txt`, set `GROQ_API_KEY`, `flask --app app run`, open /circuit-dna/

Add to your app: copy `circuit_dna/`, merge requirements, then
`from circuit_dna import bp` and `app.register_blueprint(bp)`; set MAX_CONTENT_LENGTH.
If you use CSRF protection, add the token to the two fetch calls. Put the page behind your login, since every new upload spends your quota.

Chat is text-only: it uses the saved report, not the image. OCR needs Tesseract (the Dockerfile installs it).
The cache is temporary and is lost when Render restarts.
