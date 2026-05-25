from pymongo import MongoClient
from bson.objectid import ObjectId

from flask import Flask, render_template, request, redirect, url_for
from youtube_transcript_api import YouTubeTranscriptApi
from langchain_google_genai import ChatGoogleGenerativeAI
import googleapiclient.discovery
import os
import re
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

mongo_uri = os.getenv("MONGO_URI")

client = MongoClient(mongo_uri)

db = client["youtube_notebook"]

videos_collection = db["videos"]

app = Flask(__name__)

# Initialize AI model and YouTube API using your keys from .env
model = ChatGoogleGenerativeAI(model='gemini-2.5-flash-lite')
api_key = os.getenv('GOOGLE_API_KEY')
api_key_yt = os.getenv('YOUTUBE_API_KEY')

youtube = googleapiclient.discovery.build(
    'youtube',
    'v3',
    developerKey=api_key_yt
)


@app.route('/')
def index():

    videos = list(
        videos_collection.find().sort("_id", -1)
    )

    return render_template(
        "index.html",
        videos=videos
    )


@app.route('/process', methods=['POST'])
def process():

    link = request.form['video_url']

    # 1. Slice video_id from the yt link
    if '&' in link:
        end_index = link.index('&')
    else:
        end_index = None

    try:
        video_id = link[link.index('v=') + 2:end_index]
    except ValueError:
        video_id = link.split('/')[-1].split('?')[0]

    # 2. Fetch subtitles
    yt_api = YouTubeTranscriptApi()

    transcript_list = yt_api.fetch(
        video_id,
        languages=['en', 'en-IN', 'hi']
    )

    full_text = ' '.join(
        [d['text'] for d in transcript_list.to_raw_data()]
    )

    # 3. Get video details
    req = youtube.videos().list(
        part='snippet',
        id=video_id
    )

    response = req.execute()

    title = 'Video Summary'
    thumbnail_url = ''
    links_list = []

    if 'items' in response and len(response['items']) > 0:

        video_snippet = response['items'][0]['snippet']

        title = video_snippet.get(
            'title',
            'Video Summary'
        )

        description = video_snippet.get(
            'description',
            ''
        )

        thumbnails = video_snippet.get(
            'thumbnails',
            {}
        )

        thumbnail_url = (
            thumbnails.get('maxres', {}).get('url', '')
            or thumbnails.get('high', {}).get('url', '')
        )

        link_pattern = r'https?://[^\s<>"]+|www\.[^\s<>"]+'

        links_list = re.findall(
            link_pattern,
            description
        )

    # 4. Generate summary
    prompt1 = (
        f'Create a concise, well-structured, and attractive summary '
        f'of the following text: {full_text}. '
        f'Use clear sections or bullet points. '
        f'Do not use markdown code blocks.'
    )

    result = model.invoke(prompt1)

    summary = result.content

    # 5. Save video
    video_doc = {
        "video_id": video_id,
        "title": title,
        "thumbnail_url": thumbnail_url,
        "summary": summary,
        "links_list": links_list,
        "full_text": full_text,
        "chat_history": []
    }

    existing = videos_collection.find_one(
        {"video_id": video_id}
    )

    if not existing:
        videos_collection.insert_one(video_doc)

    return redirect(
        url_for(
            'video_page',
            video_id=video_id
        )
    )


@app.route('/video/<video_id>', methods=['GET', 'POST'])
def video_page(video_id):

    data = videos_collection.find_one(
        {"video_id": video_id}
    )

    if not data:
        return "Video data not found. Please try submitting the link again."

    if request.method == 'POST':

        user_question = request.form['question']

        prompt2 = f"""
        Here is a video transcript:

        {data['full_text']}

        Answer this question accurately based only on the transcript:

        {user_question}
        """

        result = model.invoke(prompt2)

        ai_answer = result.content

        videos_collection.update_one(
            {"video_id": video_id},
            {
                "$push": {
                    "chat_history": {
                        "user": user_question,
                        "assistant": ai_answer
                    }
                }
            }
        )

        data = videos_collection.find_one(
            {"video_id": video_id}
        )

    all_videos = list(
        videos_collection.find().sort("_id", -1)
    )

    return render_template(
        "video.html",
        data=data,
        chat_history=data["chat_history"],
        all_videos=all_videos
    )


@app.route('/history')
def history():

    videos = list(
        videos_collection.find().sort("_id", -1)
    )

    return {
        "videos": [
            {
                "title": v["title"],
                "video_id": v["video_id"]
            }
            for v in videos
        ]
    }


if __name__ == '__main__':
    app.run(debug=True)