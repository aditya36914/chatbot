# Merzol Chatbot Startup Guide

## Running the Chatbot

1. Open a command prompt or PowerShell window in the chatbot directory
2. Run the command: `python app.py`
3. The server will run at http://localhost:5000
4. You can access the API documentation at http://localhost:5000/docs

## Setting Up Automatic Startup (Windows)

1. Press `Win + R` to open the Run dialog
2. Type `shell:startup` and press Enter
3. This opens the Windows Startup folder
4. Create a shortcut to the Python script or create a new .bat file with the command: `cd C:\xampp\htdocs\chatbot && python app.py`
5. Place this shortcut or .bat file in the startup folder
6. The chatbot will now start automatically when your system boots up

## Verifying the Server

After system startup, open your browser and navigate to:
http://localhost:5000/docs

If the Swagger API documentation opens, your chatbot server is running successfully.