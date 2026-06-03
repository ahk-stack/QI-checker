@echo off
REM Daily Velma Q-I checker — called by Windows Task Scheduler
REM Place this .bat file in the velma-checker folder and point the task at it.

cd /d "%~dp0"
python velma_checker.py >> run_latest.log 2>&1
