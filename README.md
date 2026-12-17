# Dialed In

A local Python web app for logging espresso and pour-over brews, tracking flavor intensity, and reviewing recipes by bean.

## Run in VS Code

1. Open this folder in VS Code.
2. Open the Command Palette and select **Tasks: Run Task**, then **Run Dialed In**. You can also run `python3 app.py` in the integrated terminal.
3. Open [Dialed In](http://127.0.0.1:8000) in your browser. Keep the terminal running while you use the app. Press **Ctrl+C** to stop it.

Python 3.9 or newer is required. The app uses only the Python standard library. It runs on your Mac and works without internet access. Entries are stored in `data/journal.sqlite3`. To back up your journal, stop the server before copying that file.

### Tests

Run `python3 -m unittest discover -s tests -v` from the project folder. Tests use temporary databases.
