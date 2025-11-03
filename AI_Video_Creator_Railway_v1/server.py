import os, io, time, random, textwrap, tempfile, sys
from pathlib import Path
import requests
from flask import Flask, render_template, send_from_directory, jsonify, request, url_for
from PIL import Image, ImageDraw, ImageFont
from moviepy.editor import VideoFileClip, ImageClip, AudioFileClip, CompositeVideoClip, concatenate_videoclips, vfx

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY","").strip()
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY","").strip()
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY","").strip()

W,H,FPS = 1080,1920,30
OUT_DIR = Path("static/output")
MUSIC_DIR = Path("static/music")
TMP_DIR = Path(tempfile.gettempdir()) / "ai_video_creator_web"
TMP_DIR.mkdir(parents=True, exist_ok=True)

PEXELS_QUERIES = [
    "rain window", "sea waves", "city night", "forest light", "river sunrise",
    "lonely road", "clouds moving", "mountain fog", "ocean", "silhouette walking",
]

app = Flask(__name__)

def next_output_path():
    i=1
    while True:
        p = OUT_DIR / f"video_{i:03d}.mp4"
        if not p.exists():
            return p
        i+=1

def generate_story():
    prompt = """
Türkçe, kısa, duygusal bir ilham metni yaz. 60-75 saniyelik seslendirmeye uygun olsun.
Ana mesaj: umut ve sabır. 3-5 kısa paragraf, sade ve vurucu.
Son cümlede küçük bir çağrı: "Bugün yeniden dene." gibi.
"""
    if OPENAI_API_KEY and OPENAI_API_KEY.startswith("sk-"):
        try:
            headers = {"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"}
            body = {
                "model": "gpt-4o-mini",
                "messages": [
                    {"role":"system","content":"You are a skilled Turkish copywriter for inspirational videos."},
                    {"role":"user","content": prompt}
                ],
                "temperature": 0.8
            }
            r = requests.post("https://api.openai.com/v1/chat/completions", headers=headers, json=body, timeout=60)
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()
        except Exception as e:
            print("OpenAI kullanılamadı, lokal metne düşülüyor:", e, file=sys.stderr)

    return (
        "Bazen her şey üst üste gelir ve insan susar.\n"
        "Ama suskunluk, vazgeçtiğin anlamına gelmez.\n\n"
        "Bir kahve molası kadar kısa bir anda bile, hayatın yönü değişebilir.\n"
        "Bugün kimse seni alkışlamasa da, küçük bir adım at.\n\n"
        "Çünkü sabır, görünmeyen bir tohumdur.\n"
        "Doğru zaman geldiğinde, en derin yerden filiz verir.\n\n"
        "Derin bir nefes al. Bu kez daha sakin, daha kararlı ol.\n"
        "Bugün yeniden dene."
    )

def elevenlabs_tts(text:str):
    voice_id = None
    try:
        headers = {"xi-api-key": ELEVENLABS_API_KEY}
        vs = requests.get("https://api.elevenlabs.io/v1/voices", headers=headers, timeout=30)
        vs.raise_for_status()
        data = vs.json()
        for v in data.get("voices", []):
            n = (v.get("name") or "").lower()
            if "belgin" in n or "cem" in n:
                voice_id = v["voice_id"]; break
        if not voice_id and data.get("voices"):
            voice_id = data["voices"][0]["voice_id"]
    except Exception as e:
        print("Voice list alınamadı:", e, file=sys.stderr)

    voice_id = voice_id or "21m00Tcm4TlvDq8ikWAM"
    out_path = TMP_DIR / "voice.mp3"
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
    headers = {"xi-api-key": ELEVENLABS_API_KEY, "Content-Type": "application/json"}
    payload = {
        "text": text,
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.7, "style": 0.6, "use_speaker_boost": True}
    }
    r = requests.post(url, headers=headers, json=payload, timeout=120)
    r.raise_for_status()
    with open(out_path, "wb") as f:
        f.write(r.content)
    return out_path

def fetch_pexels_videos(count:int=3, query:str=None):
    headers = {"Authorization": PEXELS_API_KEY}
    clips = []
    if query is None:
        query = random.choice(PEXELS_QUERIES)
    url = "https://api.pexels.com/videos/search"
    params = {"query": query, "per_page": 10, "orientation": "portrait"}
    r = requests.get(url, headers=headers, params=params, timeout=30)
    r.raise_for_status()
    data = r.json()
    vids = data.get("videos", [])
    random.shuffle(vids)
    for v in vids[:count]:
        files = sorted(v.get("video_files", []), key=lambda x: x.get("height",0), reverse=True)
        if not files: continue
        link = files[0]["link"]
        filename = TMP_DIR / f"bg_{v['id']}.mp4"
        with requests.get(link, stream=True, timeout=120) as s:
            s.raise_for_status()
            with open(filename, "wb") as f:
                for chunk in s.iter_content(chunk_size=8192):
                    if chunk: f.write(chunk)
        clips.append(filename)
        if len(clips) >= count:
            break
    return clips

def text_to_caption_images(text:str, width:int=W):
    try_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "C:\\Windows\\Fonts\\arial.ttf",
    ]
    font_path = next((p for p in try_paths if os.path.exists(p)), None)
    if font_path is None:
        raise RuntimeError("Sunucuda uygun TrueType font bulunamadı.")
    font = ImageFont.truetype(font_path, 54)

    parts = [p.strip() for p in text.split("\n") if p.strip()]
    caption_images = []
    for p in parts:
        wrapped = textwrap.fill(p, width=28)
        lines = wrapped.split("\n")
        img = Image.new("RGBA", (width, 400), (0,0,0,0))
        draw = ImageDraw.Draw(img)
        overlay = Image.new("RGBA", img.size, (0,0,0,110))
        img = Image.alpha_composite(img, overlay)
        draw = ImageDraw.Draw(img)
        y = 70
        for line in lines:
            w,h = draw.textsize(line, font=font)
            x = (width - w)//2
            draw.text((x,y), line, font=font, fill=(255,255,255,255))
            y += h + 8
        caption_images.append(img)
    return caption_images

def assemble_video(story_text, voice_path, bg_paths, music_path=None, out_path=None):
    from moviepy.editor import ImageClip, CompositeVideoClip, concatenate_videoclips, vfx, AudioFileClip, VideoFileClip
    if out_path is None:
        out_path = next_output_path()

    voice_audio = AudioFileClip(str(voice_path))
    voice_dur = voice_audio.duration
    need_total = voice_dur + 1.5

    bg_clips = []
    for p in bg_paths:
        c = VideoFileClip(str(p)).fx(vfx.resize, height=H)
        c = c.crop(width=W, height=H, x_center=c.w/2, y_center=c.h/2)
        bg_clips.append(c)
    if not bg_clips:
        from PIL import Image
        img = Image.new("RGB", (W,H), (0,0,0))
        tmp = TMP_DIR / "black.png"
        img.save(tmp)
        bg_clips = [ImageClip(str(tmp)).set_duration(need_total)]

    merged = concatenate_videoclips(bg_clips, method="compose")
    if merged.duration < need_total:
        loops = int(need_total // merged.duration) + 1
        merged = concatenate_videoclips([merged]*loops, method="compose")
    merged = merged.subclip(0, need_total).fx(vfx.fadein,0.6).fx(vfx.fadeout,0.8)

    caps = text_to_caption_images(story_text, width=W)
    caption_total = voice_dur * 0.85
    per = caption_total / max(1, len(caps))
    clips = [merged.set_audio(voice_audio)]
    t = 0.4
    for img in caps:
        tmp = TMP_DIR / f"cap_{int(time.time()*1000)}.png"
        img.save(tmp)
        ic = ImageClip(str(tmp)).set_position(("center","center")).set_duration(per).fx(vfx.fadein,0.3).fx(vfx.fadeout,0.3)
        ic = ic.set_start(t)
        clips.append(ic)
        t += per

    final = CompositeVideoClip(clips, size=(W,H))

    from moviepy.audio.AudioClip import CompositeAudioClip
    tracks = [voice_audio.volumex(1.0)]
    if music_path and os.path.exists(music_path):
        music = AudioFileClip(str(music_path)).volumex(0.15).set_duration(final.duration)
        tracks.append(music)
    final = final.set_audio(CompositeAudioClip(tracks))

    final = final.set_fps(FPS)
    final.write_videofile(str(out_path), fps=FPS, codec="libx264", audio_codec="aac", threads=4)
    return out_path

@app.route("/", methods=["GET"])
def index():
    files = sorted([p.name for p in OUT_DIR.glob("video_*.mp4")])
    keys_hint = "" if (ELEVENLABS_API_KEY and PEXELS_API_KEY) else "<p class='warn'>Uyarı: ELEVENLABS_API_KEY ve PEXELS_API_KEY tanımlı değil.</p>"
    html = render_template("index.html")
    # simple server-side placeholder fill (kept minimal)
    files_html = "".join([f"<a href='/static/output/{f}' target='_blank'>{f}</a>" for f in files[::-1]])
    return html.replace("%FILES%", files_html).replace("%KEYS_HINT%", keys_hint)

@app.route("/generate", methods=["POST"])
def generate():
    if not ELEVENLABS_API_KEY or not PEXELS_API_KEY:
        return jsonify({"ok": False, "error": "Lütfen ELEVENLABS_API_KEY ve PEXELS_API_KEY değişkenlerini tanımlayın."}), 400
    try:
        story = generate_story()
        voice = elevenlabs_tts(story)
        bgs = fetch_pexels_videos(count=3)
        music = None
        mp3s = list(MUSIC_DIR.glob("*.mp3"))
        if mp3s: 
            import random
            music = random.choice(mp3s)
        out = assemble_video(story, voice, bgs, music_path=music)
        return jsonify({"ok": True, "file": f"/static/output/{Path(out).name}"})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

if __name__ == "__main__":
    port = int(os.getenv("PORT","8080"))
    app.run(host="0.0.0.0", port=port)
