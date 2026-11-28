import argparse
import json
from contextlib import ExitStack, closing, contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from dispatch.control_http import make_control_handler
from dispatch.control_store import open_control_db
from playback.hall_http import make_hall_handler
from schedule.timeline import HALLS
from scripts.initialize import initialize_sample_revisions


@contextmanager
def festival_server(host, port, state_dir):
    if host != "127.0.0.1":
        raise ValueError("the festival launcher requires 127.0.0.1")
    state_dir.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        halls = {}
        for hall in HALLS:
            handler = make_hall_handler(state_dir / f"hall-{hall}.sqlite3", hall)
            server = stack.enter_context(ThreadingHTTPServer((host, 0), handler))
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            stack.callback(thread.join)
            stack.callback(server.shutdown)
            halls[hall] = f"http://{host}:{server.server_port}"

        database = state_dir / "control.sqlite3"
        base_handler = make_control_handler(database, halls)
        samples = Path(__file__).resolve().parent / "examples" / "festival.json"
        with closing(open_control_db(database)) as db:
            initialize_sample_revisions(db, json.loads(samples.read_text(encoding="utf-8")))

        class FestivalHandler(base_handler):
            def route(self, method, path, query, data):
                if (method, path) == ("GET", "/ready"):
                    return 200, {"ready": True, "halls": halls}
                return super().route(method, path, query, data)

        yield stack.enter_context(ThreadingHTTPServer((host, port), FestivalHandler))


def main(argv=None):
    parser = argparse.ArgumentParser(description="启动口述影像双厅放映服务")
    parser.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--state-dir", type=Path, default=Path(".festival-state"))
    args = parser.parse_args(argv)
    with festival_server(args.host, args.port, args.state_dir) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
