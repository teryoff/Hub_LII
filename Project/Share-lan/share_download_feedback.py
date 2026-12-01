import re

from flask import request


def install_download_feedback(app):
    @app.after_request
    def download_feedback(response):
        if request.endpoint != "download_file" or request.method != "GET":
            return response
        tokens = request.args.getlist("download_token")
        if len(tokens) != 1 or not re.fullmatch(r"[0-9a-f]{32}", tokens[0]):
            return response
        response.set_cookie(
            "share_download_" + tokens[0],
            str(response.status_code),
            max_age=600,
            path="/",
            secure=request.is_secure,
            httponly=False,
            samesite="Strict",
        )
        return response
