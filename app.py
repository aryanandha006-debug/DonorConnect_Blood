from flask import Flask, request, render_template, jsonify
from pymongo import MongoClient
import os
from werkzeug.utils import secure_filename
import requests  # <--- NEW IMPORT NEEDED

app = Flask(__name__)

# Configuration for file uploads
UPLOAD_FOLDER = 'static/uploads'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB limit

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

print("Starting Flask Server...")

# MongoDB Connection
client = MongoClient("mongodb://localhost:27017/")
db = client["blood_Connect"]
donors = db["donors"]
blood_requests = db["blood_requests"]
donor_responses = db["donor_responses"]

@app.route("/")
def home():
    return render_template("index.html")

# --------------------------------------------------
# CREATE BLOOD REQUEST (WITH AI OCR INTEGRATION)
# --------------------------------------------------
@app.route('/blood/request', methods=['POST'])
def create_blood_request():
    # 1. Collect the basic form data
    patient_name = request.form.get("patient_name")
    manual_blood_group = request.form.get("blood_group") # The dropdown fallback
    patient_age = request.form.get("patient_age")
    phone_number = request.form.get("phone_number")
    requester_details = request.form.get("requester_details")

    file_path = None
    ai_detected_blood_group = None

    # 2. Handle File Upload & Call AI API
    if 'request_image' in request.files:
        file = request.files['request_image']
        if file and file.filename != '':
            # Save locally first
            filename = secure_filename(file.filename)
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(file_path)

            # --- CALL GAUTHAM'S AI API ---
            print("Calling Intelligence Layer for OCR...")
            try:
                # Open the file we just saved in binary mode
                with open(file_path, 'rb') as img_file:
                    ai_url = "https://bootlessly-unsnared-arla.ngrok-free.dev/intelligence/ocr"
                    # Send as form-data with the key 'image'
                    response = requests.post(ai_url, files={'image': img_file}, timeout=15)
                    
                    if response.status_code == 200:
                        ai_data = response.json()
                        if ai_data.get("status") == "success":
                            ai_detected_blood_group = ai_data.get("blood_group_detected")
                            print(f"SUCCESS: AI Detected Blood Group -> {ai_detected_blood_group}")
                    else:
                        print(f"API Error: Received status code {response.status_code}")
            except Exception as e:
                print(f"Failed to connect to Intelligence Layer: {e}")

    # 3. Determine Final Blood Group
    # If the AI successfully read the image, use that. Otherwise, trust the manual dropdown.
    final_blood_group = ai_detected_blood_group if ai_detected_blood_group else manual_blood_group

    # 4. Save to MongoDB
    new_request = {
        "patient_name": patient_name,
        "blood_group_requested": final_blood_group, # Using the AI or Manual result
        "ai_assisted": bool(ai_detected_blood_group), # Log if AI was used successfully
        "age": patient_age,
        "phone": phone_number,
        "details": requester_details,
        "evidence_image": file_path,
        "status": "Pending"
    }
    
    blood_requests.insert_one(new_request)

    # 5. Find Matched Donors
    query = {"blood_group": final_blood_group}
    matched_donors = list(donors.find(query))

    return render_template("result.html", donors=matched_donors, patient=patient_name, requested_group=final_blood_group)

# ... [Keep your /donor/add and /donor/respond routes here] ...

if __name__ == '__main__':
    app.run(debug=True, port=5050)
