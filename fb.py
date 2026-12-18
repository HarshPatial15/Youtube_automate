"""
fb.py: Cross-post rendered 9:16 videos to Facebook Reels via the official Graph API.

Requires a Facebook Page (not a personal profile) and a Page Access Token with
`pages_manage_posts`, `pages_read_engagement`, and `publish_video` permissions:
  FB_PAGE_ID            your Facebook Page ID
  FB_PAGE_ACCESS_TOKEN  long-lived Page Access Token
  FB_ENABLED            optional ("1" or "0"; auto-enabled when both vars above are set)
"""
import os
from pathlib import Path

import requests

GRAPH_VERSION = os.getenv("FB_GRAPH_VERSION", "v21.0")
GRAPH_BASE = f"https://graph.facebook.com/{GRAPH_VERSION}"


def _config():
    page_id = os.getenv("FB_PAGE_ID", "").strip()
    token = os.getenv("FB_PAGE_ACCESS_TOKEN", "").strip()
    return page_id, token


def is_enabled():
    flag = os.getenv("FB_ENABLED", "").strip().lower()
    if flag in ("0", "false", "no", "off"):
        return False
    page_id, token = _config()
    return bool(page_id and token)


def build_reel_caption(idea, lang="hi"):
    title = (idea.get("title") or "").replace("#Shorts", "").replace("#shorts", "").strip()
    desc = (idea.get("description") or "").strip()
    genre = idea.get("genre", "comedy")
    if lang == "hi":
        tags_map = {
            "horror": "#Reels #FBReels #HorrorStory #HindiReels #Suspense #Bhoot #Bobomate",
            "sad": "#Reels #FBReels #Emotional #HindiReels #HeartTouching #Family #Bobomate",
            "comedy": "#Reels #FBReels #HindiComedy #DesiComedy #FunnyReels #Relatable #Bobomate",
        }
        cta = "ऐसी ही और कहानियों के लिए Page को Follow करें! 🔔"
    else:
        tags_map = {
            "horror": "#Reels #FBReels #Horror #ScaryStory #Suspense #Bobomate",
            "sad": "#Reels #FBReels #Emotional #StoryTime #Family #Bobomate",
            "comedy": "#Reels #FBReels #ComedyReels #Funny #Relatable #Bobomate",
        }
        cta = "Follow the page for more! 🔔"
    parts = [p for p in (title, desc, cta, tags_map.get(genre, tags_map["comedy"])) if p]
    return "\n\n".join(parts)


def check_auth():
    page_id, token = _config()
    if not (page_id and token):
        raise RuntimeError("Set FB_PAGE_ID and FB_PAGE_ACCESS_TOKEN environment variables first.")
    me = requests.get(f"{GRAPH_BASE}/me", params={"fields": "id,name", "access_token": token}, timeout=30)
    if me.ok:
        me_data = me.json()
        if str(me_data.get("id")) != str(page_id):
            print(
                f"WARNING: Token belongs to '{me_data.get('name')}' (id={me_data.get('id')}), "
                f"not Page id={page_id}. Switch 'User or Page' to your Page in Graph API Explorer!"
            )
    r = requests.get(
        f"{GRAPH_BASE}/{page_id}",
        params={"fields": "id,name", "access_token": token},
        timeout=30,
    )
    if not r.ok:
        raise RuntimeError(f"Facebook auth check failed ({r.status_code}): {r.text[:400]}")
    data = r.json()
    print(f"Facebook Page connected: {data.get('name')} (id={data.get('id')})")
    return data


def upload_reel(video_path, idea, lang="hi"):
    """Upload a vertical MP4 as a published Facebook Reel. Returns (video_id, reel_url)."""
    page_id, token = _config()
    if not (page_id and token):
        raise RuntimeError("FB_PAGE_ID and FB_PAGE_ACCESS_TOKEN are required.")

    path = Path(video_path)
    file_size = path.stat().st_size

    # Step 1: initialize Reels upload session
    start_res = requests.post(
        f"{GRAPH_BASE}/{page_id}/video_reels",
        data={"upload_phase": "start", "access_token": token},
        timeout=30,
    )
    if start_res.status_code == 403 and '"code":200' in start_res.text:
        # Some Business apps in Development mode block /video_reels; fall back to /{page_id}/videos
        caption = build_reel_caption(idea, lang=lang)
        with open(path, "rb") as fh:
            vid_res = requests.post(
                f"{GRAPH_BASE}/{page_id}/videos",
                data={"description": caption, "access_token": token},
                files={"source": (path.name, fh, "video/mp4")},
                timeout=180,
            )
        if not vid_res.ok:
            raise RuntimeError(f"FB Reels & Video upload failed ({vid_res.status_code}): {vid_res.text[:400]}")
        video_id = vid_res.json()["id"]
        video_url = f"https://www.facebook.com/{page_id}/videos/{video_id}"
        print("Uploaded to Facebook Page Video:", video_url)
        return video_id, video_url
    if not start_res.ok:
        raise RuntimeError(f"FB Reels start failed ({start_res.status_code}): {start_res.text[:400]}")
    start_data = start_res.json()
    video_id = start_data["video_id"]
    upload_url = start_data["upload_url"]

    # Step 2: upload raw MP4 bytes
    with open(path, "rb") as fh:
        up_res = requests.post(
            upload_url,
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(file_size),
            },
            data=fh,
            timeout=180,
        )
    if not up_res.ok:
        raise RuntimeError(f"FB Reels binary upload failed ({up_res.status_code}): {up_res.text[:400]}")

    # Step 3: publish Reel with caption
    caption = build_reel_caption(idea, lang=lang)
    fin_res = requests.post(
        f"{GRAPH_BASE}/{page_id}/video_reels",
        data={
            "upload_phase": "finish",
            "video_id": video_id,
            "video_state": "PUBLISHED",
            "description": caption,
            "access_token": token,
        },
        timeout=60,
    )
    if not fin_res.ok:
        raise RuntimeError(f"FB Reels publish failed ({fin_res.status_code}): {fin_res.text[:400]}")

    reel_url = f"https://www.facebook.com/reel/{video_id}"
    print("Uploaded to Facebook Reels:", reel_url)
    return video_id, reel_url
