# Aviora

Aviora is a Windows desktop app that finds the cheapest flights when your dates are flexible.
You pick a place, a period and how many nights you want to stay. Aviora checks every possible departure day and shows which one is the cheapest.

![Search results](docs/results.png)

## Features

- **Flexible dates** – choose whole months or an exact period, a fixed stay or a range of nights, and only the weekdays you can leave on
- **Up to 3 departure places** – compares them side by side, for example Vienna, Budapest and London
- **Anywhere** – no destination in mind? It finds the cheapest places in Europe or in the whole world
- **Return or one way**, direct flights or flights with stops
- **Coloured price calendar** – green days are cheap, red days are expensive
- **Three views** – simple cards, a sortable table with filters, and charts
- **Price check on Skyscanner** – opens the flight on Skyscanner and saves the price shown there
- **Favourites** – saves a flight, keeps its price history and can watch it in the background with Windows notifications
- **Slovak and English**, light and dark theme, several window modes

![Charts by departure place](docs/charts.png)

## How it works

1. The search is split into small jobs, one for each departure day, length of stay and departure place.
2. A background worker sends them to the public flight search of Kiwi.com, a few at a time. If the service is busy, it slows down and tries again.
3. For a range of nights, a quick pass finds rough prices first. The exact prices follow, starting with the cheapest days.
4. Everything is stored in a local SQLite database, so results appear while the search is still running and stay there after you close the app.
5. Kiwi prices are estimates. **Verify** loads the same flight on Skyscanner in a separate window and reads the price from the page.

The interface is a web page shown in a desktop window. A small server inside the app connects it with the Python code. The server listens only on your own computer and needs a random key that changes at every start.

## Installation

Run `Aviora-Setup.exe`. It installs only for the current user and needs no administrator rights.
To update, run the newer installer. Your searches and favourites stay.

**Requirements:** 64-bit Windows 10 (version 1803 or newer) or Windows 11, Microsoft Edge WebView2 Runtime (usually already installed) and an internet connection.

The installer is not digitally signed, so Windows may warn about an unknown publisher.

## Run from source

You need Python 3.9 or newer.

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py
```

`python main.py --dev` starts only the server, so you can open the app in a browser at `http://127.0.0.1:5210`.

### Tests

```powershell
.venv\Scripts\python -m unittest test_app
```

The tests do not use the internet.

### Build the installer

You need Python 3.13, PyInstaller and [Inno Setup](https://jrsoftware.org/isinfo.php). Raise the number in `version.py` first.

```powershell
python instalacka\postav.py <path to ISCC.exe> <work folder> <output folder>
```

## Project structure

| File | Purpose |
|---|---|
| `main.py` | Starts the app, its window or the background mode |
| `server.py` | Local web server and API |
| `kiwi.py` | Kiwi search and the background worker |
| `skyscanner.py` | Reads verified prices from Skyscanner |
| `dayprices.py` | Prices for the calendar in the search form |
| `places.py`, `country_names.py`, `airports.json` | Search for countries, cities and airports |
| `db.py` | SQLite database |
| `window.py`, `desktop.py`, `splash.py` | Window modes, Windows integration and the start animation |
| `static/` | User interface in HTML, CSS and JavaScript, without a framework |
| `instalacka/` | Icon and installer scripts |
| `test_app.py` | Automated tests |

Comments in the code are in Slovak.

## Data and privacy

There is no account and no analytics. Searches, favourites and settings stay in `%LOCALAPPDATA%\Aviora`, or in the `data` folder when you run the app from source.
The app connects to Kiwi.com for flights and airline logos, and to Skyscanner when you verify a price or open a link.

## Good to know

- Prices change all the time. Always check the final price on the seller's website before you buy.
- If Skyscanner changes its page, the app may stop reading prices from it until it is updated.
- Aviora is a personal project. It is not connected with Kiwi.com or Skyscanner.
