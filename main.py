"""
An application for generating relevant sports commentary in real time via the official Rocket League API
    Copyright (C) 2026 David Beaver

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""


import asyncio
import json
import announcer
import tts
import time
import random
import sys
import config
import state
from ui import CommentaryUI

HOST = "127.0.0.1"
PORT = 49123

from state import (
    TEAM_0,
    TEAM_1,
    SCORE_TEAM_0,
    SCORE_TEAM_1,
    GAME_CLOCK,
    GAME_PLAYING,
    IS_OVERTIME,
    REPLAY_START_TIME,
    REPLAY_END_TIME
)

# Assists always trigger before goals, therefore we maintain a queue to handle them in order.
ASSIST_QUEUE = []

TIME_AT_LAST_ANNOUNCEMENT = 300
MAX_INTERVAL_BETWEEN_ANNOUNCEMENTS = 12
ENABLE_BALL_HIT_EVENT = False

def strip_erranwous_json(raw: str) -> str:
    # The announcer prompts instruct the model to reply as a JSON array,
    # e.g. ["Great goal!", "Orange is really struggling."]
    # Strip markdown code fences in case the model wraps the JSON in them.
    stripped = raw
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[-1]  # drop the opening ```json line
    if stripped.endswith("```"):
        stripped = stripped.rsplit("```", 1)[0]  # drop the closing ```
    stripped = stripped.strip()
    return stripped


def trigger_announcer(type, message, announcersTriggered):

    global TIME_AT_LAST_ANNOUNCEMENT

    if announcersTriggered not in ['one', 'two', 'both']:
        return

    TIME_AT_LAST_ANNOUNCEMENT = state.GAME_CLOCK
    
    if (announcersTriggered == 'one' or announcersTriggered == 'both') and config.ENABLE_ANNOUNCER_1:
        
        announcerMessage = announcer.agent.invoke(
            {"messages": [{"role": "user", "content": message}]},
            announcer.get_config(),
            context=announcer.AnnouncerContext(announcer=1)
        )

        processedAnnouncerMessage = strip_erranwous_json(announcerMessage["messages"][-1].content)

        print(f"Announcer 1: [{type}] - {processedAnnouncerMessage}")
        
        if config.ENABLE_AUDIO_GENERATION:
            tts.speak(type, processedAnnouncerMessage, 1)


    if (announcersTriggered == 'two' or announcersTriggered == 'both') and config.ENABLE_ANNOUNCER_2:
        continueMessage = f"Add the color commentary from the previous announcer line, but don't restate anything that was previously mentioned - PREVIOUS MESSAGE: {message}"
        contentValue = continueMessage if announcersTriggered == 'both' else message
        
        announcerMessage = announcer.agent.invoke(
            {"messages": [{"role": "user", "content": contentValue}]},
            announcer.get_config(),
            context=announcer.AnnouncerContext(announcer=2)
        )
        processedAnnouncerMessage = strip_erranwous_json(announcerMessage["messages"][-1].content)
        print(f"Announcer 2: [{type}] - {processedAnnouncerMessage}")
        if config.ENABLE_AUDIO_GENERATION:
            tts.speak(type, processedAnnouncerMessage, 2)


def parse_messages(buffer: str):
    # Extract all complete JSON objects from a buffer, return (messages, remainder).

    messages = []
    i = 0
    while i < len(buffer):
        # Skip whitespace
        while i < len(buffer) and buffer[i].isspace():
            i += 1
        if i >= len(buffer):
            break
        decoder = json.JSONDecoder()
        try:
            obj, end_idx = decoder.raw_decode(buffer, i)
            messages.append(obj)
            i += end_idx - i
        except json.JSONDecodeError:
            # Incomplete message — wait for more data
            break
    return messages, buffer[i:]


def update_score(data: dict):
    local_score_team_0 = 0
    local_score_team_1 = 0

    players = data.get("Players", [])
    for player in players:
        team = player.get("TeamNum")
        if team == 0:
            local_score_team_0 += player.get("Goals", 0)
        elif team == 1:
            local_score_team_1 += player.get("Goals", 0)

    state.SCORE_TEAM_0 = local_score_team_0
    state.SCORE_TEAM_1 = local_score_team_1


def handle_time(data: dict):
    global TIME_AT_LAST_ANNOUNCEMENT, MAX_INTERVAL_BETWEEN_ANNOUNCEMENTS, ENABLE_BALL_HIT_EVENT
    milestones = [240, 180, 120, 60, 30]
    previous_game_clock = state.GAME_CLOCK

    global TIME_AT_LAST_ANNOUNCEMENT

    state.GAME_CLOCK = data["Game"]["TimeSeconds"]
    # print(f"Time: {state.GAME_CLOCK} seconds remaining")

    # if it's been a while since the last announcemnt, allow for a BallHit event
    TIME_SINCE_LAST_ANNOUNCEMENT = TIME_AT_LAST_ANNOUNCEMENT - state.GAME_CLOCK
    if TIME_SINCE_LAST_ANNOUNCEMENT >= MAX_INTERVAL_BETWEEN_ANNOUNCEMENTS:
        ENABLE_BALL_HIT_EVENT = True
    
    if state.GAME_PLAYING and state.GAME_CLOCK > 0:
        for milestone in milestones:
            if state.GAME_CLOCK == milestone:
                trigger_announcer("info", f"{state.GAME_CLOCK} seconds remaining - Score: {state.SCORE_TEAM_0} to {state.SCORE_TEAM_1} - Summarize the match so far", 'both')
                break

    # If it's the last 10 seconds of the game and the score is tied, trigger an announcer alert
    if state.GAME_CLOCK <= 10 and state.SCORE_TEAM_0 == state.SCORE_TEAM_1:
        trigger_announcer("alert", f"It's the last few seconds of the game and the score is tied at {state.SCORE_TEAM_0} to {state.SCORE_TEAM_1} - if no one scores, the game will go into overtime!", 'one')


def set_teams(data: dict):
    if state.TEAM_0 != "" and state.TEAM_1 != "":
        return
    
    teams = data["Game"]["Teams"]
    for team in teams:
        team_num = team["TeamNum"]
        name = team["Name"]
        if team_num == 0:
            state.TEAM_0 = name
        elif team_num == 1:
            state.TEAM_1 = name
    print(f"Teams updated: Team 0 = {state.TEAM_0}, Team 1 = {state.TEAM_1}")


async def handle_message(msg: dict):
    global ENABLE_BALL_HIT_EVENT
    event = msg.get("Event")

    data = msg.get("Data", {})
    if isinstance(data, str):
        data = json.loads(data)

    match event:

        case "UpdateState":

            #print(f"UpdateState: {data}")

            # If the game is curently in progress, make sure GAME_PLAYING is True (uses ball touched to determine if the game is in progress - that's the only differentiating factor between pregame countdown and an in-progress game clock countdown)
            if data["Game"]["TimeSeconds"] > 0 and data["Game"]["Ball"]["TeamNum"] != 255:
                state.GAME_PLAYING = True

            update_score(data)
            handle_time(data)
            set_teams(data)
            if data["Game"]["bOvertime"] == True:
                state.IS_OVERTIME = True


        case "MatchInitialized":
            state.GAME_PLAYING = True
            trigger_announcer("MatchInitialized", f"New game starting - teams are {state.TEAM_0} and {state.TEAM_1}", 'both')


        case "GoalScored":
            if not state.GAME_PLAYING:
                return

            scorer_data = data.get("Scorer") or {}
            scorer = scorer_data.get("Name")
            team = scorer_data.get("TeamNum")
            speed = data["GoalSpeed"]
            remaining_time = 300 - data["GoalTime"]
            remaining_time_announcement = f"{remaining_time} seconds remaining"

            # The game can emit a placeholder GoalScored event before the
            # actual scorer is known.  It has no scorer name (even though
            # BallLastTouch may name the player), so it is not a real goal
            # announcement and must be completely ignored.
            if not isinstance(scorer, str) or not scorer.strip():
                print(f"Ignored placeholder goal scored event")
                return

            scorer = scorer.strip()

            print(f"⚽ GOAL by {scorer} ({team}) at {speed:.1f} UU/s!")
            print(f"Speed: {speed:.1f}")
            print(f"Remaining time: {remaining_time} seconds")

            local_score_team_0 = state.SCORE_TEAM_0
            local_score_team_1 = state.SCORE_TEAM_1

            # Add one goal to whatever team scored (score state does not update until tick after the goal event)
            if team == 0:
                local_score_team_0 += 1
            elif team == 1:
                local_score_team_1 += 1

            assist_mention = ""
            if ASSIST_QUEUE:
                assist_event, assist_player, assist_team, assist_teamName = ASSIST_QUEUE.pop(0)
                assist_mention = f"assisted by {assist_player}"

            if scorer and team is not None:
                trigger_announcer("GoalScored", f"Goal scored by {scorer} for team ({team}) - {assist_mention} - the score is now {local_score_team_0} to {local_score_team_1} - {remaining_time_announcement }", 'both')


        case "StatfeedEvent":
            if not state.GAME_PLAYING:
                return
            
            event = data['EventName']
            player = data['MainTarget']['Name']
            team = data['MainTarget']['TeamNum']
            teamName = state.TEAM_0 if team == 0 else state.TEAM_1

            #print(f"Statfeed event: {event} by player {player}")

            if "Goal" in event or event == "Shot" or event == "HatTrick":
                return

            if event == "Assist":
                # Delay so that goal info makes it to TTS first, add to queue
                ASSIST_QUEUE.append((event, player, team, teamName))
                return

            if event is not None:
                print(f"-------->>>> Statfeed event: {data}")
                trigger_announcer("StatfeedEvent", f"Statfeed event: {event} by player {player} for team {teamName}", 'one')

        case "BallHit":
            if not state.GAME_PLAYING:
                return

            player = data['Players'][0]['Name']

            if ENABLE_BALL_HIT_EVENT:
                trigger_announcer("BallHit", f"Ball hit by player {player}", 'one')
                trigger_announcer("BallHit", f"Say something funny about the game", 'two')
                ENABLE_BALL_HIT_EVENT = False

        case "CrossbarHit":
            player = data['BallLastTouch']['Player']['Name']
            # print(f"Crossbar hit by player {player} - Waiting to see if it results in a goal")
            # # Wait for a short duration to see if a goal is scored after the crossbar hit
            # CURRENT_BLUE_SCORE = state.SCORE_TEAM_0
            # CURRENT_ORANGE_SCORE = state.SCORE_TEAM_1

            # GOAL_SCORED = (SCORE_TEAM_0 != CURRENT_BLUE_SCORE) or (SCORE_TEAM_1 != CURRENT_ORANGE_SCORE)

            # if not GOAL_SCORED:
            #     if player is not None:
            #         trigger_announcer("CrossbarHit", f"Crossbar hit by player {player}", 'one')


        case "GoalReplayStart":
            if not state.GAME_PLAYING:
                return
            
            #save time to REPLAY_START_TIME 
            state.REPLAY_START_TIME = time.time()


        case "GoalReplayEnd":
            if not state.GAME_PLAYING:
                return
            
            state.REPLAY_END_TIME = time.time()

            REPLAY_DURATION = state.REPLAY_END_TIME - state.REPLAY_START_TIME

            #print(f'Replay duration: {REPLAY_DURATION} seconds')

            # If REPLAY_DURATION is shorter than 5 seconds, skip the replay commentary
            if REPLAY_DURATION < 5:
                return
            
            # Randomly decide whether to trigger a comment about the replay
            trigger_comment = random.choice([True, False])

            #if trigger_comment == True:
                #trigger_announcer("GoalReplayEnd", f"Short 2-4 word vague comment about the replay (always give context that you are referencing the replay): 'Amazing replay. That's a beautiful goal.' / 'That replay was incredible.' / 'What great footage. Amazing shot there.'", 'two')

            state.REPLAY_START_TIME = 0
            state.REPLAY_END_TIME = 0


        case "CountdownBegin":
            if state.IS_OVERTIME:
                trigger_announcer("CountdownBegin", "Heading into overtime! First goal wins the game. Convey excitement!", "both")


        case "MatchEnded":
            winner = data.get("WinnerTeamNum")
            print(f"Match ended: data = {data}")
            team = state.TEAM_0 if winner == 0 else state.TEAM_1
            print(f"🎉 Match over! {team} wins!")
            if winner is not None:
                trigger_announcer("MatchEnded", f"Match ended - final score: {state.SCORE_TEAM_0} to {state.SCORE_TEAM_1}", 'both')
                trigger_announcer("Signoff", "Signoff and thank you for watching!", 'one')

            announcer.reset_match()
            state.GAME_PLAYING = False
            state.GAME_PLAYING = False

        case "MatchDestroyed":
            if state.GAME_PLAYING:
                print("Match destroyed.")
                trigger_announcer("MatchDestroyed", "The game has suddenly ended. Thank everyone for joining and sign off.", 'one')
                announcer.reset_match()
                state.GAME_PLAYING = False
                state.GAME_PLAYING = False

        case "PodiumStart":
            return

        case _:
            if event != "ClockUpdatedSeconds":
                print(f"-------> Unhandled Event: [{event}]", data)


async def main(status_callback=None):
    print("""
        RocketLeagueLiveCommentary  Copyright (C) 2026  David Beaver
          
        This program comes with ABSOLUTELY NO WARRANTY.
        This is free software, and you are welcome to redistribute it
        under certain conditions.
          
        You should have received a copy of the GNU General Public License
        along with this program.  If not, see <https://www.gnu.org/licenses/>.
          
          """)


    print(f"Connecting to {HOST}:{PORT}...")
    if status_callback:
        status_callback(f"Connecting to Rocket League at {HOST}:{PORT}…")
    try:
        reader, writer = await asyncio.open_connection(HOST, PORT)
    except OSError as error:
        print(f"Unable to connect: {error}")
        if status_callback:
            status_callback("Waiting for Rocket League event feed")
        return
    print("Connected! Waiting for events...\n")
    if status_callback:
        status_callback("Connected — waiting for match events")

    buffer = ""
    try:
        while True:
            chunk = await reader.read(4096)
            if not chunk:
                print("Connection closed by game.")
                if status_callback:
                    status_callback("Event feed disconnected")
                break

            buffer += chunk.decode("utf-8")
            messages, buffer = parse_messages(buffer)
            for msg in messages:
                await handle_message(msg)
    except (asyncio.CancelledError, KeyboardInterrupt):
        print("Shutting down...")
    finally:
        writer.close()
        await writer.wait_closed()


if __name__ == "__main__":
    CommentaryUI(main).run()
