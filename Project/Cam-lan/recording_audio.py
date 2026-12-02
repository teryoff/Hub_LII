"""Добавляем синхронизированную дорожку PCM в контейнер без перекодирования или потери видео."""
import os
import subprocess
from uuid import uuid4
from audit_logging import log_event


def attach_audio(video, audio, duration, encoder, *, camera_id='', register=None):
    if audio is None:
        return
    output = video.with_name(video.name + '.' + uuid4().hex + '.audio.part')
    process = None
    try:
        with audio.wav(duration) as wav:
            if wav is None:return
            command = [encoder(), '-nostdin', '-hide_banner', '-loglevel', 'error', '-y',
                       '-i', str(video), '-i', str(wav), '-map', '0:v:0', '-map', '1:a:0',
                       '-c:v', 'copy', '-c:a', 'aac', '-b:a', '96k', '-t', str(duration),
                       '-movflags', '+faststart', '-f', 'mp4', str(output)]
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
            if register:register(process)
            if process.wait(timeout=15) != 0:
                raise RuntimeError('audio_mux_failed')
            output.replace(video)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        # Если звук камеры пропал, сохраняем успешно закодированное видео.
        try:log_event('camlan', 'AUDIO_RECORDING_FAILED', f'camera_id={camera_id} error={type(error).__name__}')
        except Exception:pass
    finally:
        if process is not None and process.poll() is None:
            process.kill();process.wait(timeout=5)
        if register:register(None)
        output.unlink(missing_ok=True)
        audio.close()
