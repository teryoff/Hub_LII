"""При каждой загрузке создаём ZIP агента с отдельными учётными данными устройства."""
from pathlib import Path
import stat
import tempfile
import zipfile
from urllib.parse import urlsplit
from flask import abort, g, request, send_file
from agent_auth import issue_agent, remove_agent
from agent_listener import agent_port

CLIENT_ARCHIVE_NAME = "агент для компов.zip"
CLIENT_SOURCE = Path(__file__).resolve().parents[2] / "Offline" / "infolan" / "агент для компов"


def install_client_download(app):
    @app.context_processor
    def client_availability():
        return {"client_archive_available": (CLIENT_SOURCE / "agent.py").is_file()}

    @app.post("/download-client")
    def download_client():
        source = CLIENT_SOURCE
        if not (source / "agent.py").is_file():
            abort(404)
        files = [source / name for name in ("agent.py", "agent_protocol.py", "metrics_sampler.py", "setup_wol.py", "start agent.bat",
                 "Offline/install_offline.bat", "Offline/imports.txt")]
        files.extend(sorted((source / "Offline/wheels").glob("*.whl")))
        for path in files:
            for part in (path, *path.parents):
                if part == source.parent:
                    break
                info = part.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    abort(400)
        server = urlsplit(request.host_url)
        config = f"SERVER_SCHEME=http\nSEND_TO={server.hostname}\nSERVER_PORT={agent_port()}\n"
        archive_file = tempfile.TemporaryFile(mode="w+b")
        agent_id = None
        try:
            with zipfile.ZipFile(archive_file, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for path in files:
                    archive.write(path, Path("агент для компов") / path.relative_to(source))
                agent_id, key = issue_agent(g.account["user_id"])
                archive.writestr("агент для компов/config.txt", config + f"AGENT_ID={agent_id}\nAGENT_KEY={key}\n")
            archive_file.seek(0)
            return send_file(archive_file, as_attachment=True, download_name=CLIENT_ARCHIVE_NAME)
        except BaseException:
            archive_file.close()
            if agent_id:
                remove_agent(agent_id)
            raise
