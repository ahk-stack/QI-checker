@echo off
REM Daily Velma Q-I checker — called by Windows Task Scheduler at 09:00 Tunisia time
cd /d "%~dp0"
python velma_checker.py >> run_scheduler.log 2>&1
