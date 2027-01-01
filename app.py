# Standalone entry point. In an existing app, copy only the two lines using circuit_dna.
from flask import Flask, redirect
from circuit_dna import bp

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.register_blueprint(bp)

@app.get("/")
def home():
    return redirect("/circuit-dna/")
