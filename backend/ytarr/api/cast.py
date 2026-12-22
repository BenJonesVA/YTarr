"""Casting to a TV. The Chromecast fetches the video itself, without the browser's session
cookie, so a signed-in user asks for a cast link: a short-lived signed token naming the video
and the user. The token routes serve the file, subtitles and thumbnail to whoever holds it, and
stop working when it expires, the user is removed, or the video goes."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlmodel import Session

from ytarr.api.videos import (
    MIME,
    _media,
    _subtitles,
    _video,
    stream_response,
    subtitles_response,
    thumb_response,
)
from ytarr.auth import require_user
from ytarr.config import get_env
from ytarr.db.models import User, Video, VideoStatus
from ytarr.db.session import get_session
from ytarr.logs import get_logger

log = get_logger(__name__)
router = APIRouter(prefix="/api", tags=["cast"])

# Long enough for the longest video with pauses: the TV keeps fetching ranges as it plays.
CAST_FOR = 12 * 3600
# The Default Media Receiver plays MP4 and WebM, not Matroska.
CASTABLE = {".mp4", ".webm"}
# Every Chromecast since the 2nd generation plays these; HEVC and AV1 only newer models.
SAFE_CODECS = {"h264", "vp8", "vp9"}
# The Chromecast's player loads subtitles and images cross-origin.
CORS = {"Access-Control-Allow-Origin": "*"}


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_env().secret_key(), salt="ytarr-cast")


def make_token(video_id: str, user_id: int) -> str:
    return _signer().dumps({"v": video_id, "u": user_id})


def _from_token(token: str, s: Session) -> Video:
    try:
        data = _signer().loads(token, max_age=CAST_FOR)
    except SignatureExpired as e:
        raise HTTPException(403, "This cast link has expired") from e
    except BadSignature as e:
        raise HTTPException(403, "Not a valid cast link") from e
    if not isinstance(data, dict) or s.get(User, data.get("u")) is None:
        raise HTTPException(403, "Not a valid cast link")
    return _video(s, str(data.get("v")))


def video_codec(path: Path) -> str | None:
    """The first video stream's codec, from ffprobe; None when it can't tell."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0"]
            + ["-show_entries", "stream=codec_name", "-of", "csv=p=0", str(path)],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("ffprobe failed", path=str(path), error=str(e))
        return None
    return out.strip().splitlines()[0].strip() if out.strip() else None


@router.post("/videos/{video_id}/cast")
def cast_link(
    video_id: str, user: User = Depends(require_user), s: Session = Depends(get_session)
) -> dict[str, Any]:
    """What a sender needs to cast a video: token links (relative to the site's address), the
    content type, and a warning when the TV may not be able to play it."""
    v = _video(s, video_id)
    if v.status != VideoStatus.DOWNLOADED or not v.file_path:
        raise HTTPException(404, "This video isn't downloaded")
    p = _media(v.file_path)
    if p.suffix.lower() not in CASTABLE:
        raise HTTPException(
            409, "Chromecast can't play MKV files. Set the container to MP4 for future downloads."
        )
    assert user.id is not None
    base = f"/api/cast/{make_token(v.id, user.id)}"
    codec = video_codec(p)
    warning = None
    if codec and codec not in SAFE_CODECS:
        warning = f"This video is {codec.upper()}, which older Chromecasts can't play."
    return {
        "stream_url": f"{base}/stream",
        "content_type": MIME[p.suffix.lower()],
        "thumb_url": f"{base}/thumb",
        "subtitles": [
            {"lang": lang, "url": f"{base}/subtitles/{lang}.vtt"} for lang in _subtitles(v)
        ],
        "codec": codec,
        "warning": warning,
        "expires_in": CAST_FOR,
    }


@router.get("/cast/{token}/stream")
def cast_stream(token: str, s: Session = Depends(get_session)) -> Response:
    return stream_response(_from_token(token, s), headers=CORS)


@router.get("/cast/{token}/subtitles/{lang}.vtt")
def cast_subtitles(token: str, lang: str, s: Session = Depends(get_session)) -> Response:
    return subtitles_response(_from_token(token, s), lang, headers=CORS)


@router.get("/cast/{token}/thumb", response_model=None)
def cast_thumb(token: str, s: Session = Depends(get_session)) -> Response:
    v = _from_token(token, s)
    return thumb_response(v, v.id, headers=CORS)
