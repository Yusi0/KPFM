"""리캡 카드에 쓰는 로블록스 아바타를 받아 avatars/ 폴더와 avatars.json을 만든다.

    python avatars.py        recap.json에 있는 선수 중 아직 없는 이미지만 받는다
    python avatars.py --all  전부 다시 받는다 (아바타를 바꾼 경우)

브라우저에서 로블록스 API를 직접 부를 수 없고(CORS) 이미지 주소도 만료되므로 파일로 둔다.
"""
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.path.join(HERE, "avatars")
INDEX = os.path.join(HERE, "avatars.json")
KINDS = {"full": "avatar", "head": "avatar-headshot"}


def _fetch(url, body=None):
    request = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def main(refresh):
    with open(os.path.join(HERE, "recap.json"), encoding="utf-8") as f:
        data = json.load(f)
    both = {**(data.get("s33") or {}).get("players", {}), **data["players"]}
    names = [p["nickname"] for p in both.values()]
    found = json.loads(_fetch("https://users.roblox.com/v1/usernames/users",
                              {"usernames": names, "excludeBannedUsers": False}))["data"]
    ids = {d["requestedUsername"].lower(): int(d["id"]) for d in found}
    os.makedirs(FOLDER, exist_ok=True)
    for kind, endpoint in KINDS.items():
        want = [i for i in ids.values() if refresh or not os.path.exists(os.path.join(FOLDER, f"{i}-{kind}.png"))]
        if not want:
            continue
        data = json.loads(_fetch(f"https://thumbnails.roblox.com/v1/users/{endpoint}"
                                 f"?userIds={','.join(map(str, want))}&size=420x420&format=Png"))["data"]
        for d in data:
            url = d.get("imageUrl") or ""
            if d.get("state") != "Completed" or not url.startswith("https://") or ".rbxcdn.com/" not in url:
                continue
            image = _fetch(url)
            if not image.startswith(b"\x89PNG\r\n\x1a\n"):
                continue
            with open(os.path.join(FOLDER, f"{int(d['targetId'])}-{kind}.png"), "wb") as f:
                f.write(image)

    index = {}
    for name, user_id in sorted(ids.items()):
        entry = {kind: f"avatars/{user_id}-{kind}.png" for kind in KINDS
                 if os.path.exists(os.path.join(FOLDER, f"{user_id}-{kind}.png"))}
        if entry:
            index[name] = entry
    with open(INDEX, "w", encoding="utf-8", newline="\n") as f:
        json.dump(index, f, separators=(",", ":"))
    files = os.listdir(FOLDER)
    size = sum(os.path.getsize(os.path.join(FOLDER, n)) for n in files)
    print(f"선수 {len(names)}명 중 계정 {len(ids)}명, 전신 {sum('full' in e for e in index.values())}개, "
          f"얼굴 {sum('head' in e for e in index.values())}개, 파일 {len(files)}개 {size // 1024}KB")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main("--all" in sys.argv[1:])
