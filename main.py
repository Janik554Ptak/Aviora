"""Spustenie appky.

python main.py          okno na ploche
python main.py --dev    iba server, appka sa otvorí v prehliadači
"""
import logging
import socket
import sys
import threading

from werkzeug.serving import make_server

import server
from window import SIZE, SMALLEST, Frame


def free_port(preferred):
    for port in (preferred, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("Nenašiel sa voľný port")


def main():
    if "--dev" in sys.argv:
        server.start(desktop=False)
        print("Aviora beží na http://127.0.0.1:5210", flush=True)
        make_server("127.0.0.1", 5210, server.app, threaded=True).serve_forever()
        return

    import webview
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    server.start(desktop=True)
    port = free_port(5211)
    http = make_server("127.0.0.1", port, server.app, threaded=True)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    now, frame = server.settings(), Frame()
    window = webview.create_window("Aviora", "http://127.0.0.1:%d/" % port, js_api=frame, width=SIZE[0], height=SIZE[1], min_size=SMALLEST,
                                   background_color="#F1F5FA" if now["theme"] == "light" else "#0B1220")
    frame._attach(window, now["window"], now["theme"])

    def close_others():
        for other in list(webview.windows):
            if other is not window:
                other.destroy()

    window.events.closed += close_others
    # private_mode=False: súhlas s cookies na Skyscanneri stačí potvrdiť raz.
    webview.start(private_mode=False)


if __name__ == "__main__":
    main()
