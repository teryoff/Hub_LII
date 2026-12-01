"""Publish event recordings as browser-compatible H.264 MP4 after encoding completes."""
import os
import subprocess
from uuid import uuid4
from continuous_recording import encoder_path
from recording_audio import attach_audio


def write_recording(target, frames, fps, *, audio=None):
    partial=target.with_name(target.name+'.'+uuid4().hex+'.part')
    process=None
    try:
        command=[encoder_path(),'-hide_banner','-loglevel','error','-f','image2pipe',
                 '-vcodec','mjpeg','-framerate',str(fps),'-i','pipe:0','-an',
                 '-c:v','libx264','-preset','veryfast','-threads','2','-pix_fmt','yuv420p',
                 '-vf','pad=ceil(iw/2)*2:ceil(ih/2)*2','-movflags','+faststart','-f','mp4',str(partial)]
        process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0)
        for frame in frames:process.stdin.write(frame)
        process.stdin.close()
        if process.wait(timeout=30)!=0:
            raise RuntimeError('Не удалось записать MP4 (FFmpeg)')
        attach_audio(partial, audio, len(frames) / fps, encoder_path)
        audio = None
        partial.replace(target)
    finally:
        if process is not None and process.poll() is None:
            process.kill();process.wait(timeout=5)
        if process is not None and not process.stdin.closed:
            try:process.stdin.close()
            except BrokenPipeError:pass
        partial.unlink(missing_ok=True)
        if audio is not None:audio.close()
