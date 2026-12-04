"""개발자 답장·공지 보내기: 저장소 messages.json 에 추가하고 push.
사용: python tools/reply.py <답장ID 또는 all> "보낼 말"
  - 답장ID: 신고 글 아래 '답장 ID: `a3f9c2d1`' 의 8자리 → 그 사람만 받음
  - all: 모든 사용자에게 공지 (처음 켠 사람에게는 예전 공지가 안 보임)
사용자 매크로는 켤 때와 10분마다 확인해서 창으로 보여줌."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "messages.json")


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    to, text = sys.argv[1].strip(), " ".join(sys.argv[2:]).strip()
    try:
        data = json.load(open(PATH, encoding="utf-8"))
    except FileNotFoundError:
        data = {"_설명": "컴프야 매크로가 켤 때와 10분마다 읽는 개발자 답장·공지. to = 답장ID(8자리) 또는 all",
                "messages": []}
    mid = f"m{int(time.time())}"
    data["messages"].append({"id": mid, "to": to, "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
                             "text": text})
    data["messages"] = data["messages"][-200:]
    json.dump(data, open(PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    subprocess.run(["git", "-C", ROOT, "add", "messages.json"], check=True)
    subprocess.run(["git", "-C", ROOT, "commit", "-q", "-m", f"메시지 보냄 → {to}"], check=True)
    subprocess.run(["git", "-C", ROOT, "push", "-q", "origin", "main"], check=True)
    print(f"보냄 ({mid} → {to}). 사용자 매크로가 10분 안에 받아요.")


if __name__ == "__main__":
    main()
