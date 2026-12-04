@echo off
setlocal
set "player=%~dp0..\simulation\Builds\Windows\TrafficLabOriginal\TrafficLabOriginal.exe"
set "replay=%~dp0..\output\evolved_rules\runs\demo\replays\7000.json"
if not "%~1"=="" set "replay=%~f1"
if not exist "%replay%" (
    echo Run Part 1 in this checkout first, or drop your replay JSON onto this launcher.
    pause
    exit /b 1
)
if not exist "%player%" (
    echo In Unity Hub open the simulation folder from this checkout with Unity 6000.6.0f1.
    echo Select Traffic Lab ^> Build Original Windows app, then double-click this launcher again.
    echo For the default game you can also open "Watch in browser.html" in this folder.
    pause
    exit /b 1
)
start "" "%player%" --replay "%replay%"
