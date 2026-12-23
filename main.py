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
        print("Letenky bežia na http://127.0.0.1:5210", flush=True)
        make_server("127.0.0.1", 5210, server.app, threaded=True).serve_forever()
        return

    import webview
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    server.start(desktop=True)
    port = free_port(5211)
    http = make_server("127.0.0.1", port, server.app, threaded=True)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    window = webview.create_window("Letenky", "http://127.0.0.1:%d/" % port, width=1320, height=860, min_size=(900, 620))

    def close_others():
        for other in list(webview.windows):
            if other is not window:
                other.destroy()

    window.events.closed += close_others
    # private_mode=False: súhlas s cookies na Skyscanneri stačí potvrdiť raz.
    webview.start(private_mode=False)


if __name__ == "__main__":
    main()
