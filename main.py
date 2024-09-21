import base64
import json
import os
from flask import Flask, request, Response , jsonify, url_for,send_from_directory
from flask_sock import Sock
from pydub import AudioSegment
import speech_recognition as sr
import websocket
import threading
import time
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
import spacy
import openai
import pandas as pd
from google.cloud import texttospeech
import pyttsx3
from flask_cors import CORS 


PORT = 5000
DEBUG = False
INCOMING_CALL_ROUTE = '/'
WEBSOCKET_ROUTE = '/realtime'
TEST_AUDIO_ROUTE = '/test_audio'

openai.api_key = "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"

app = Flask(__name__)
sock = Sock(app)

CORS(app, resources={r"/*": {"origins": "*", "methods": ["GET", "POST", "OPTIONS"], "allow_headers": ["Content-Type", "Authorization"]}})


PUBLIC_AUDIO_PATH = "static/audio"
if not os.path.exists(PUBLIC_AUDIO_PATH):
    os.makedirs(PUBLIC_AUDIO_PATH)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///transcripts.db'  # Using SQLite for simplicity
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False


db = SQLAlchemy(app)

class Transcript(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey('client.id'), nullable=False)
    text = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, nullable=False, default=db.func.current_timestamp())
    client = db.relationship('Client', back_populates='transcripts')


class Client(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    first_name = db.Column(db.String(50), nullable=True)
    last_name = db.Column(db.String(50), nullable=True)
    transcripts = db.relationship('Transcript', back_populates='client')
    def __repr__(self):
        return f"<Client {self.first_name} {self.last_name}>"
    

class Agent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    first_name = db.Column(db.String(50), nullable=False)
    last_name = db.Column(db.String(50), nullable=False)
    email = db.Column(db.String(100), unique=True, nullable=False)
    phone_number = db.Column(db.String(20), unique=True, nullable=True)
    active_calls = db.Column(db.Integer, default=0)

    def __repr__(self):
        return f"<Agent {self.first_name} {self.last_name}>"


@app.route('/agents', methods=['POST'])
def create_agent():
    data = request.get_json()  # Get the JSON data from the request

    # Ensure that the necessary fields are present in the request
    if not data or 'first_name' not in data or 'last_name' not in data or 'email' not in data:
        return jsonify({"error": "Missing required fields"}), 400

    # Check if the agent with the same email or phone number already exists
    existing_agent = Agent.query.filter((Agent.email == data['email']) | (Agent.phone_number == data.get('phone_number'))).first()
    if existing_agent:
        return jsonify({"error": "Agent with this email or phone number already exists"}), 400

    # Create a new agent
    new_agent = Agent(
        first_name=data['first_name'],
        last_name=data['last_name'],
        email=data['email'],
        phone_number=data.get('phone_number'),
        active_calls=data.get('active_calls', 0)  # Set active calls to 0 by default if not provided
    )

    # Add to the database
    try:
        db.session.add(new_agent)
        db.session.commit()
        return jsonify({
            "message": "Agent created successfully",
            "agent": {
                "id": new_agent.id,
                "first_name": new_agent.first_name,
                "last_name": new_agent.last_name,
                "email": new_agent.email,
                "phone_number": new_agent.phone_number,
                "active_calls": new_agent.active_calls
            }
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


# Load your CSV into a DataFrame
dbc = pd.read_csv('questions_answers.csv')  # Ensure your CSV has columns 'question' and 'response'

# Function to check if the question exists in the database
def get_answer_from_db(question):
    # Search for a matching question in the DataFrame, using case-insensitive matching
    match = dbc[dbc['question'].str.lower() == question.lower()]
    if not match.empty:
        return match['response'].values[0]
    return None

# Function to get a response from GPT-3
import requests



def ask_gemini(question):
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash-latest:generateContent?key=AIzaSyAo4ReKCR1pucA5AF8zuE1IkiNWeoTa0nM"  # Replace with your actual API key
    headers = {
        "Content-Type": "application/json"
    }

    # Construct the payload according to the Gemini API
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": question
                    }
                ]
            }
        ]
    }

    response = requests.post(url, headers=headers, json=payload)

    if response.status_code == 200:
        # Check if the structure is as expected
        json_response = response.json()
        condidates = json_response.get('candidates')
        
        if condidates and len(condidates) > 0:
            parts = condidates[0].get('content').get('parts')
            if parts and len(parts) > 0:
                return parts[0].get('text', 'No text available')  # Return the text, or a fallback message
        return "No valid response from Gemini."
    else:
        return f"Error: {response.status_code}, {response.text}"


def text_to_speech_offline(text, filename="response.mp3"):
    engine = pyttsx3.init()

    # List all available voices and pick an English voice
    voices = engine.getProperty('voices')
    for voice in voices:
        if 'en' in voice.languages:
            engine.setProperty('voice', voice.id)  # Set the voice to the first English voice found
            break

    # Save the file to the public static/audio directory
    file_path = os.path.join(PUBLIC_AUDIO_PATH, filename)
    engine.save_to_file(text, file_path)
    engine.runAndWait()

    return file_path  # Return the file path for further use


# Main function to handle questions
def handle_question(question):
    answer = get_answer_from_db(question)
    if answer:
        return answer
    else:
        return "Please contact an agent to receive assistance."

# Example usage
customer_question = "How do I reset my password?"  # Example question
answer = handle_question(customer_question)
print(answer)



with app.app_context():
    db.create_all()



class TwilioTranscriber:
    def __init__(self):
        self.recognizer = sr.Recognizer()  # Create a SpeechRecognition recognizer
        self.audio_data = []

    def stream(self, audio_chunk):
        self.on_audio_received(audio_chunk)

    def on_audio_received(self, audio_chunk):
        self.audio_data.append(audio_chunk)

    def transcribe(self):
        if not self.audio_data:
            return "No audio data to transcribe."
        
        # Concatenate audio data and convert to audio format
        audio_full = b''.join(self.audio_data)
        audio_file = "temp_audio.wav"
        
        # Save audio data to a temporary file
        with open(audio_file, 'wb') as f:
            f.write(audio_full)

        # Use SpeechRecognition to transcribe
        with sr.AudioFile(audio_file) as source:
            audio = self.recognizer.record(source)  # Read the entire audio file

        try:
            result = self.recognizer.recognize_google(audio)
        except sr.UnknownValueError:
            print("Could not understand audio")
        except sr.RequestError as e:
            print(f"Could not request results from Google Speech Recognition service; {e}")

    def close(self):
        print("Closing Session")

@app.route(INCOMING_CALL_ROUTE, methods=['GET', 'POST'])
def receive_call():
    if request.method == 'POST':
        xml = f"""
<Response>
    <Say>
        Speak to see your speech transcribed in the console
    </Say>
    <Connect>
        <Stream url='wss://{request.host}{WEBSOCKET_ROUTE}' />
    </Connect>
</Response>
""".strip()
        return Response(xml, mimetype='text/xml')
    else:
        return "Real-time phone call transcription app"

@sock.route(WEBSOCKET_ROUTE)
def transcription_websocket(ws):
    transcriber = None
    while True:
        data = json.loads(ws.receive())
        event = data.get('event')
        if event == "connected":
            transcriber = TwilioTranscriber()
            print('Transcriber connected')
        elif event == "start":
            print('Twilio started')
        elif event == "media" and transcriber:
            payload_b64 = data['media']['payload']
            payload_mulaw = base64.b64decode(payload_b64)
            transcriber.stream(payload_mulaw)
            transcriber.transcribe()  # Transcribe the audio
        elif event == "stop" and transcriber:
            print('Twilio stopped')
            transcriber.close()


# Load the English NLP model
nlp = spacy.load("en_core_web_sm")

def extract_names_and_questions(transcript):
    # Process the transcript with the NLP model
    doc = nlp(transcript)

    # Initialize variables
    first_name = None
    last_name = None
    questions = []

    # Extract names
    for ent in doc.ents:
        if ent.label_ == "PERSON":
            names = ent.text.split()  # Split the name into parts
            if len(names) > 1:
                first_name = names[0]  # Assume the first part is the first name
                last_name = names[1]    # Assume the second part is the last name
            elif names:  # If only one name part is found
                first_name = names[0]  # Treat it as the first name

    # Extract question based on "my question is" or similar phrases
    question_phrases = ["my question is", "I would like to ask", "I have a question"]
    for sent in doc.sents:
        sent_text = sent.text.lower()
        for phrase in question_phrases:
            if phrase in sent_text:
                # Extract the question part following the phrase
                question_start = sent_text.find(phrase) + len(phrase)
                questions.append(sent_text[question_start:].strip())
                break  # Stop looking once we find a question

    return first_name, last_name, questions

# Example usage
transcript = "Hello, my name is John Doe. My question is, how can I reset my password?"
first_name, last_name, questions = extract_names_and_questions(transcript)

print(f"First Name: {first_name}, Last Name: {last_name}, Questions: {questions}")


@app.route(TEST_AUDIO_ROUTE, methods=['POST'])
def test_audio():
    # Ensure an audio file is provided in the request
    if 'audio' not in request.files:
        return "No audio file provided", 400

    file = request.files['audio']
    print("Received audio file")

    try:
        # Convert the audio file to WAV format using pydub
        audio = AudioSegment.from_file(file).set_frame_rate(8000).set_channels(1)
        audio.export("test_audio.wav", format="wav")
        print("Audio file converted to WAV")

        # Use the TwilioTranscriber to process the audio file
        transcriber = TwilioTranscriber()

        # Ensure the recognizer is initialized correctly
        print("Initializing recognizer")
        with sr.AudioFile("test_audio.wav") as source:
            audio_data = transcriber.recognizer.record(source)
            print("Audio data recorded")

            try:
                result = transcriber.recognizer.recognize_google(audio_data)
                print("Transcription result:", result)
                first_name, last_name, questions = extract_names_and_questions(result)
                print(f"First Name: {first_name}, Last Name: {last_name}, question: {questions}")
                client = Client.query.filter_by(first_name=first_name, last_name=last_name).first()
                if client is None:
                    # Create a new client if they do not exist
                    client = Client(first_name=first_name, last_name=last_name)
                    db.session.add(client)
                    db.session.commit()
                    print("New client created:", client)
                else:
                    print("Client already exists:", client)
                print(questions)
                if len(questions)>0:
                    questions_string = " ".join(questions)
                    ask_question(questions_string)

            except sr.UnknownValueError:
                print("Google Speech Recognition could not understand audio")
                return "Audio could not be understood", 500
            except sr.RequestError as e:
                print(f"Could not request results from Google Speech Recognition service; {e}")
                return "Request error", 500

        return "Audio processed and transcribed", 200

    except Exception as e:
        print("Error:", e)  # Log the error with more detail
        return str(e), 500


@app.route('/clients', methods=['GET'])
def get_clients():
    clients = Client.query.all()
    return {
        "clients": [{"id": client.id, "first_name": client.first_name, "last_name": client.last_name} for client in clients]
    }, 200

@app.route('/clients/<int:id>', methods=['GET'])
def get_client_by_id(id):
    client = Client.query.get(id)
    if client:
        return {
            "id": client.id,
            "first_name": client.first_name,
            "last_name": client.last_name
        }, 200
    else:
        return {"error": "Client not found"}, 404



@app.route('/clients/search', methods=['GET'])
def get_client_by_name():
    first_name = request.args.get('first_name')
    last_name = request.args.get('last_name')
    
    client = Client.query.filter_by(first_name=first_name, last_name=last_name).first()
    if client:
        return {
            "id": client.id,
            "first_name": client.first_name,
            "last_name": client.last_name
        }, 200
    else:
        return {"error": "Client not found"}, 404@app.route('/agents', methods=['GET'])
    

@app.route('/agents', methods=['GET'])
def get_agents():
    agents = Agent.query.all()
    return {
        "agents": [{"id": agent.id, "first_name": agent.first_name, "last_name": agent.last_name, "email": agent.email} for agent in agents]
    }, 200


def get_least_busy_agent():
    return Agent.query.order_by(Agent.active_calls).first()


# @app.route('/ask', methods=['POST'])
@app.route('/ask', methods=['POST'])
def ask_question(question):
    if not question:
        return jsonify({"error": "Aucune question fournie"}), 400

    # Check if the question exists in the CSV or database
    answer = get_answer_from_db(question)
    
    if not answer:
        try:
            answer = ask_gemini(question)
        except Exception as e:
            return jsonify({"error": str(e)}), 500
    
    # Convert the answer to speech and store it in the public folder
    try:
        audio_file_path = text_to_speech_offline(answer)

        # Generate the public URL for the audio file
        public_url = url_for('static', filename=f"audio/{os.path.basename(audio_file_path)}", _external=True)

        return jsonify({"question": question, "answer": answer, "audio": public_url}), 200

    except Exception as e:
        return jsonify({"error": "Failed to convert text to speech", "details": str(e)}), 500
    
@app.route('/static/audio/<path:filename>')
def serve_audio(filename):
    return send_from_directory('static/audio', filename, mimetype='audio/mpeg')


if __name__ == "__main__":
    app.run(port=PORT, debug=DEBUG)
