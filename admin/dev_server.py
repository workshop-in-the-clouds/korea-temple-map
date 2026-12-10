"""관리자 웹을 이 컴퓨터에서 시험하는 서버 (기획서 9장).

사용 예 (저장소 맨 위 폴더에서):
    py -X utf8 admin/dev_server.py                     # 저장소의 data/ 를 읽고 쓴다
    py -X utf8 admin/dev_server.py --root <시험용 폴더>  # 그 폴더의 data/ 를 읽고 쓴다

브라우저에서 http://127.0.0.1:8765/ 를 연다.

- 관리자 웹(admin/ 폴더)을 보여 주고, 관리자 웹이 쓰는 GitHub REST API 두 가지
  (파일 읽기 GET, 파일 만들기·고치기 PUT, /repos/{owner}/{repo}/contents/{path})를
  흉내 내어 --root 폴더의 파일을 읽고 쓴다. GitHub에는 아무것도 보내지 않는다.
- 커밋은 하지 않는다. 파일만 바뀌므로 git diff로 확인하고 직접 커밋하거나 되돌린다.
- 토큰을 쓰지 않는다. 관리자 웹도 '로컬 시험' 모드에서는 토큰을 보내지 않는다.
- 127.0.0.1에서만 열린다. data/ 아래 파일만 읽고 쓴다.
- GitHub처럼 파일의 blob SHA를 맞춰 보고, 그사이 파일이 바뀌었으면 409로 거절한다.
- 작업 폴더의 줄 끝이 CRLF여도(git의 core.autocrlf) GitHub에 있는 모양(LF)으로 바꿔
  돌려준다. 쓸 때는 받은 그대로(LF) 쓴다.
"""

import argparse
import base64
import hashlib
import json
import re
import sys
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ADMIN_DIR = Path(__file__).resolve().parent
CONTENTS = re.compile(r"^/api/repos/([^/]+)/([^/]+)/contents/(.+)$")
REPO = re.compile(r"^/api/repos/([^/]+)/([^/]+)$")
RAW = "application/vnd.github.raw"


def blob_sha(data: bytes) -> str:
    """git이 파일 내용에 붙이는 SHA-1 (GitHub API의 sha와 같은 값)."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


class Handler(SimpleHTTPRequestHandler):
    root: Path = None
    object_limit = 1024 * 1024  # GitHub: 이보다 큰 파일은 JSON 응답에 내용이 없다

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ADMIN_DIR), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    # --- 정적 파일: admin/ 의 웹 파일만 ---
    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/"):
            return self.api_get(path)
        if path.endswith(".py"):
            return self.send_json(HTTPStatus.NOT_FOUND, {"message": "Not Found"})
        return super().do_GET()

    def do_PUT(self):
        path = urlsplit(self.path).path
        m = CONTENTS.match(path)
        if not m:
            return self.send_json(HTTPStatus.NOT_FOUND, {"message": "Not Found"})
        target = self.data_path(unquote(m.group(3)))
        if target is None:
            return self.send_json(HTTPStatus.FORBIDDEN, {"message": "data/ 아래 파일만 쓸 수 있다"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            message = body["message"]
            new = base64.b64decode(body["content"], validate=True)
        except (ValueError, KeyError, TypeError):
            return self.send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"message": "Invalid request: message와 content(Base64)가 필요하다"})
        if target.exists():
            current = blob_sha(self.read_lf(target))
            if not body.get("sha"):
                return self.send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"message": "Invalid request. \"sha\" wasn't supplied."})
            if body["sha"] != current:
                return self.send_json(HTTPStatus.CONFLICT, {"message": f"{target.name} is at {current} but expected {body['sha']}"})
            status = HTTPStatus.OK
        else:
            status = HTTPStatus.CREATED
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(new)
        rel = target.relative_to(self.root).as_posix()
        print(f"[쓰기] {rel} ({len(new):,}바이트) — {message.splitlines()[0] if message else ''}", flush=True)
        self.send_json(status, {"content": {"path": rel, "sha": blob_sha(new), "size": len(new)},
                                "commit": {"sha": None, "message": message, "local": True}})

    def api_get(self, path):
        m = REPO.match(path)
        if m:
            return self.send_json(HTTPStatus.OK, {"full_name": f"{m.group(1)}/{m.group(2)}", "default_branch": "main",
                                                  "local": True})
        m = CONTENTS.match(path)
        if not m:
            return self.send_json(HTTPStatus.NOT_FOUND, {"message": "Not Found"})
        target = self.data_path(unquote(m.group(3)))
        if target is None or not target.is_file():
            return self.send_json(HTTPStatus.NOT_FOUND, {"message": "Not Found"})
        data = self.read_lf(target)
        if (self.headers.get("Accept") or "").startswith(RAW):
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        rel = target.relative_to(self.root).as_posix()
        small = len(data) <= self.object_limit
        self.send_json(HTTPStatus.OK, {
            "type": "file", "name": target.name, "path": rel, "size": len(data), "sha": blob_sha(data),
            "encoding": "base64" if small else "none",
            "content": base64.encodebytes(data).decode("ascii") if small else "",
        })

    def data_path(self, rel):
        """data/ 아래의 파일 경로만 돌려준다. 그 밖이면 None."""
        target = (self.root / rel).resolve()
        data_dir = (self.root / "data").resolve()
        if data_dir not in target.parents:
            return None
        return target

    @staticmethod
    def read_lf(path):
        return path.read_bytes().replace(b"\r\n", b"\n")

    def send_json(self, status, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        sys.stderr.write("%s\n" % (fmt % args))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", type=Path, default=ADMIN_DIR.parent, help="data/ 폴더가 든 폴더 (기본: 저장소)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--object-limit", type=int, default=Handler.object_limit,
                   help="이보다 큰 파일은 GitHub처럼 JSON 응답에 내용을 넣지 않는다 (시험용)")
    args = p.parse_args()
    root = args.root.resolve()
    if not (root / "data").is_dir():
        sys.exit(f"오류: {root}에 data/ 폴더가 없다")
    Handler.root = root
    Handler.object_limit = args.object_limit
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"관리자 웹 로컬 시험: http://127.0.0.1:{args.port}/  (읽고 쓰는 곳: {root / 'data'})", flush=True)
    print("GitHub에는 아무것도 보내지 않는다. 바뀐 파일은 git diff로 확인한다. 끝내려면 Ctrl+C.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
