# Dialed In

Dialed In is a local coffee journal for home baristas. Log espresso and pour-over brews, see how a bean tasted across different brews, and save the recipes you want to make again.

## What you can do

- **Today** shows the day's brews and gives you a quick way to log a new one. Record your dose, grind setting, temperature, brew time, and espresso yield or pour-over water. Rate aroma, acidity, sweetness, body, and finish to see them on a radar chart.
- **Journal** lets you filter past brews by bean or brewing method. Open an entry to edit it, brew it again, or save its settings as a recipe.
- **Recipes** lets you create and reuse espresso and pour-over recipes. For pour-over, record each pour or wait as a step and see the cumulative water weight. Scale a recipe by coffee or water weight, then start a new brew with the scaled amounts. At a 1:15 ratio, 30 g of coffee calls for 450 g of water.
- **Beans** keeps track of your beans' origins, roasters, roast dates, roast levels, and tasting notes. Each profile links to its past brews. Removing a bean from the saved list preserves those entries.

## Run in VS Code

Dialed In requires Python 3.9 or newer and uses the Python standard library.

1. Open this folder in VS Code.
2. Open the Command Palette and select **Tasks: Run Task**, then **Run Dialed In**. You can also run `python3 app.py` in the integrated terminal.
3. Open [Dialed In](http://127.0.0.1:8000) in your browser. Keep the terminal running while you use the app. Press **Ctrl+C** to stop it.

## Local data

Dialed In works offline and is accessible from the computer running it. Brews, recipes, and beans are saved in `data/journal.sqlite3`. To back up your journal, stop the server and copy that file.

## Tests

Run `python3 -m unittest discover -s tests -v` from the project folder. Tests use temporary databases.
