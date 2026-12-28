# Aviora

Aviora is a Windows desktop app that finds the cheapest flights, best of all when your dates are flexible.
You pick a place, a period and how many nights you want to stay. Aviora checks every possible departure day and shows which one is the cheapest.

![Search results](docs/results.png)

## Features

- **Your account** – sign in on another computer and your searches, favourites, watched routes and settings are there. Everybody who signs in on the same computer sees only their own. You can also use Aviora without an account
- **Flexible dates** – choose whole months or an exact period, a fixed stay (also ±1 or ±3 nights) or a range of nights, and only the weekdays you can leave on
- **Exact dates** – all flights on the chosen days and the prices up to 3 days earlier and later
- **Price with baggage** – cabin or checked baggage can be included already when searching, and Skyscanner is then checked with the same baggage
- **Travel to the airport** – tick it, choose your town and Aviora adds a bus or train there and back, so airports are compared by the whole price
- **Airports near you** – up to 300 km away, sorted by how many places you can fly to directly. They are chosen by the city in your profile, or by the approximate place of your internet connection, which can be turned off
- **Up to 3 departure places** – compares them side by side, for example Vienna, Budapest and London
- **Anywhere** – no destination in mind? It finds the cheapest places in Europe or in the whole world
- **Return or one way**, direct flights or flights with stops
- **Coloured price calendar** – green days are cheap, red days are expensive, two months are filled in a few seconds
- **Three views** – simple cards, a sortable table with filters, and charts of price by day, length of stay, travel time and airline. At the same price the shorter flight comes first, and the card offers other returns that cost the same
- **Price check on Skyscanner** – opens the flight on Skyscanner and saves the price shown there
- **Watch a whole route** – set your price and Aviora checks the entire period every 3 hours, then tells you when something drops to it and checks it on Skyscanner
- **Price per person** – shown next to the total when more people travel
- **Exact hours for groups** – Kiwi.com sometimes shows two or more people a higher price than it really sells for. With one tick Aviora also asks for the exact departure hours, where the lower price appears, and shows what the usual answer would be
- **Split a group** (Beta) – low fares sometimes have only a few seats left. For 2 to 8 people Aviora can also try every way to divide the group across flights that leave close to each other from the same airport, and shows it when it saves money. It also checks the price for the whole group more precisely
- **Split the flight** (Beta) – fly out to one city and back from another, or home to a different airport, for example Vienna to Osaka and back from Tokyo to Budapest. It is still one booking, and Aviora shows how much it saves against a regular flight of the same day
- **Compare flights** – put 2 or 3 flights side by side, the best value in each row is highlighted
- **Favourites** – saves a flight, checks its price every hour, also in the background, and keeps its price history. The price you verified on Skyscanner is the main one. Sort and filter the flights by price, travel time, nights, departure place, baggage and more, and compare them in a table or in charts. Flights are split by destination and compared only within it. You always see whether a cabin bag and a checked bag are in the price, and at every stop where it is and how long you wait
- **Keeps running next to the clock** – closing the window only hides it, one click brings you back where you left off, and a sound and a small window in the corner tell you when a search is finished, even over a full-screen game
- **37 languages and 30 currencies**, light and dark theme, several window modes

![Charts by departure place](docs/charts.png)

![Airports near your town](docs/airports.png)

![Sign in or continue without an account](docs/account.png)

## How it works

1. The search is split into small jobs, one for each departure day, length of stay and departure place.
2. A background worker sends them to the public flight search of Kiwi.com at a steady pace the service allows. If it is busy, the worker slows down and tries again.
3. Whole weeks are estimated first, so you see prices within seconds. The exact prices follow, starting with the cheapest days. Prices from the last hour are reused, older ones are shown at once and loaded again.
4. Then every departure day is checked a second time. Kiwi.com does not always list its cheapest flight, so Aviora asks for anything below the lowest known price until nothing is left. If you tick exact hours, one and two travellers show which hours are cheap and the whole group is then asked for exactly those.
5. If you tick split flights, one more question per departure day asks for all your departure places and all destination cities together. Aviora picks the trips that return from another city or to another airport and compares them with the regular price.
6. Everything is stored in a local SQLite database, so results appear while the search is still running and stay there after you close the app.
7. Kiwi prices are estimates. **Verify** loads the same flight on Skyscanner in a separate window and reads the price from the page. Up to three flights are checked at once.

With travel to the airport, connections that fit the flight times come from FlixBus and RegioJet. They are looked up exactly for the cheapest flights and for a flight you open. For the others the price is estimated from them and marked "about". Where no connection fits, fuel for a car is used.

Nearby airports are picked one by one: each time the airport that adds the most new direct destinations, where a destination counts less the farther the airport is. Your own airport is always offered. Routes come from [Eurostat](https://ec.europa.eu/eurostat/databrowser/product/view/avia_par_de) (2024), other airports are estimated from passenger numbers.

Searching always runs on your computer. If you are signed in, a finished search is compressed and saved to a [Supabase](https://supabase.com) database, and your other computers download it. Without internet the app keeps working and syncs later.

Prices are stored in euros. Other currencies are converted with the daily rates of the European Central Bank.

The interface is a web page shown in a desktop window. A small server inside the app connects it with the Python code. The server listens only on your own computer and needs a random key that changes at every start.

## Installation

Download `Aviora-Setup.exe` from the [latest release](https://github.com/Janik554Ptak/Aviora/releases/latest) and run it. It installs only for the current user and needs no administrator rights. You can choose the folder and the shortcuts.
The app looks for a new version when it starts and offers to install it. If you are signed in, it also looks every 5 minutes while it is open. Your searches and favourites stay.

**Requirements:** 64-bit Windows 10 (version 1803 or newer) or Windows 11, Microsoft Edge WebView2 Runtime (usually already installed) and an internet connection.

The installer is not digitally signed, so Windows may warn about an unknown publisher.

## Run from source

You need Python 3.9 or newer.

```powershell
python -m venv .venv
.venv\Scripts\pip install -r app\requirements.txt
.venv\Scripts\python app\main.py
```

`python app\main.py --dev` starts only the server, so you can open the app in a browser at `http://127.0.0.1:5210`.

### Tests

```powershell
.venv\Scripts\python -m unittest
```

The tests do not use the internet.

### Release a new version

1. Push your changes.
2. Describe the new version at the top of `docs/changelog.json`, in English and Slovak.
3. Raise the number in `app/version.py` and push it too.

GitHub Actions then runs the tests, builds the installer and publishes it as a [release](https://github.com/Janik554Ptak/Aviora/releases). Installed apps offer it at the next start, or within a few minutes if the person is signed in, and show what is new.

### Build the installer yourself

You need Python 3.13, PyInstaller and [Inno Setup](https://jrsoftware.org/isinfo.php).

```powershell
python installer\build.py <path to ISCC.exe> <work folder> <output folder>
```

## Project structure

```text
app/               starts the app
  main.py          window, background mode and development server
  Spustit.bat      starts the app from source with a double click
  requirements.txt, version.py

flights/           flight prices
  kiwi.py          Kiwi search and the background worker
  skyscanner.py    reads verified prices from Skyscanner
  dayprices.py     prices for the calendar in the search form
  hours.py         asks for exact hours when Kiwi hides a lower price from a group
  split.py         looks for a cheaper way to divide a group across flights
  jaw.py           looks for trips that return from another city or to another airport

account/           sign-in and sync, only for people with an account
  account.py       registration, sign-in, forgotten password, profile
  sync.py          keeps searches, favourites and settings the same on all computers
  cloud.py         requests to Supabase
  secret.py        encrypts the sign-in with Windows

places/            search for countries, cities and airports
  places.py
  country_names.py, airports.json
  location.py      your approximate place, to suggest airports near you
  reach.json       where each airport flies to
  names.json       names of cities and countries in other languages

transport/         buses, trains and driving distance to the airport
  rides.py

languages/         texts of the app, one JSON file for each language
currencies/        exchange rates of the European Central Bank

database/          SQLite database
server/            local web server and API

updates/
  updates.py       finds, checks and installs new versions
  news.py          what is new in each version

desktop/           everything that belongs to Windows
  window.py        window modes, hiding next to the clock
  system.py        single instance, start with Windows, what to announce
  notice.py        small window in the corner, visible over games too
  sounds.py        sounds made from notes
  splash.py        start animation

frontend/          the page shown in the window, without a framework
  index.html
  css/             one file for each part of the page
  js/              one file for each part of the page
  img/             icons

.github/           builds and publishes a release
installer/         icon, PyInstaller and Inno Setup scripts
tests/             automated tests
docs/              screenshots, changelog.json, database.sql, terms and e-mail templates
```

Comments in the code are in Slovak.

## Data and privacy

There are no analytics. Without an account, searches, favourites and settings stay in `%LOCALAPPDATA%\Aviora`, or in the `data` folder when you run the app from source.
The app connects to Kiwi.com for flights and airline logos, to Skyscanner when you verify a price or open a link, and to GitHub to look for a new version.
To suggest airports near you, it asks [GeoJS](https://www.geojs.io) for the approximate place of your internet connection and saves it on your computer, rounded to about 10 km. You can turn this off in the settings.
When you type a town, it is looked up in [Open-Meteo](https://open-meteo.com) (places © [GeoNames](https://www.geonames.org), CC BY 4.0) and among the stops of FlixBus and RegioJet.

Only if you turn on travel to the airport, the town you typed, the airport and the day are sent to FlixBus and RegioJet, and the town and the airport to [OSRM](https://project-osrm.org) for the driving distance (map data © OpenStreetMap contributors).
If you choose another currency than the euro, it also downloads the daily rates from the European Central Bank.

### Account

With an account, your e-mail, profile (name, year of birth, gender, city, postal code and country, all optional), settings, favourites, watched routes and searches are also saved in a Supabase database in Frankfurt. Searches are deleted there after 7 days. The author of Aviora manages the database and can see them.

- Passwords go straight to Supabase, which stores only their hash. The app never saves them.
- The sign-in saved on your computer is encrypted by Windows and works only for your Windows user.
- Rules in the database let each person read and change only their own rows. The key in the source code is public and opens nothing by itself.
- In your profile you can download everything saved about you or delete the account with all its data.

The full text is in [Terms and privacy](docs/terms.en.md) ([slovensky](docs/terms.sk.md)). The app shows it in the menu.

Anyone can create an account, up to 200 people for now. To run your own copy, create a Supabase project, run `docs/database.sql` in its SQL editor and put its address and publishable key in `account/cloud.py`. For e-mails to anyone, set your own SMTP server in the Supabase dashboard and paste `docs/email-confirm.html` and `docs/email-password.html` into its e-mail templates.

## Languages

The app starts in English and in the currency of your Windows. You can change both in the settings.
To add a language, copy `languages/en.json`, save it under the code of the language and translate the texts. City and country names come from Wikidata and Unicode CLDR.

## Good to know

- Prices change all the time. Always check the final price on the seller's website before you buy.
- If Skyscanner changes its page, the app may stop reading prices from it until it is updated.
- The translations were not checked by native speakers. If you find a mistake, fix it in the file of that language.
- Aviora is a personal project. It is not connected with Kiwi.com, Skyscanner, FlixBus, RegioJet or Supabase.
