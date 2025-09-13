from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import mysql.connector
import google.generativeai as genai
import asyncio
import requests
import json
import re

# Initialize variables
current_key_index = 0
api_keys = []

def get_db_connection():
    return mysql.connector.connect(
        host="localhost",
        user="root",
        password="",
        database="merzol_database"
    )

# Function to load API keys from database
def load_api_keys():
    global api_keys
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    try:
        # Get active Gemini API keys from the database
        cursor.execute("SELECT api_key FROM apis WHERE api_service = 'Gemini' AND is_active = 1")
        results = cursor.fetchall()
        
        # If we found API keys in the database, use them
        if results and len(results) > 0:
            api_keys = [row['api_key'] for row in results]
        # Otherwise, use default keys (for backward compatibility)
        else:
            api_keys = [
                "AIzaSyCUF3h5dd2_QTwZJR22XuYxOFsVvolw7No",
                "AIzaSyANVXbQBkR-ixtP7VdWRdM6UTDplNcgfwY",
                "AIzaSyCyIx199AK3byRXeE_ljNrIUJR3EE52nzA"
            ]
    except Exception as e:
        print(f"Error loading API keys: {e}")
        # Fallback to default keys if there's an error
        api_keys = [
            "AIzaSyCUF3h5dd2_QTwZJR22XuYxOFsVvolw7No",
            "AIzaSyANVXbQBkR-ixtP7VdWRdM6UTDplNcgfwY",
            "AIzaSyCyIx199AK3byRXeE_ljNrIUJR3EE52nzA"
        ]
    finally:
        cursor.close()
        conn.close()

def configure_genai():
    global current_key_index
    if not api_keys:
        load_api_keys()
    
    if api_keys:
        genai.configure(api_key=api_keys[current_key_index])
    else:
        raise Exception("No API keys available")

# Load API keys and configure genai
load_api_keys()
configure_genai()

def get_model():
    return genai.GenerativeModel("gemini-1.5-flash")

model = get_model()

app = FastAPI(
    title="Merzol Chatbot API",
    description="AI-powered educational chatbot for Merzol platform",
    version="2.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class ChatRequest(BaseModel):
    question: str
    chapter_id: int

class ChatResponse(BaseModel):
    answer: str

# get_db_connection function is defined at the top of the file

@app.post("/ask", response_model=ChatResponse)
async def ask_question(request: ChatRequest):
    global current_key_index, model

    user_question = request.question.strip()
    chapter_id = request.chapter_id

    if not user_question:
        raise HTTPException(status_code=400, detail="Question cannot be empty")
    if not chapter_id:
        raise HTTPException(status_code=400, detail="Chapter ID is required")
    
    # Check for greetings
    greeting_patterns = ["hello", "hi", "hey", "greetings", "good morning", "good afternoon", "good evening"]
    if any(greeting.lower() in user_question.lower() for greeting in greeting_patterns):
        return ChatResponse(
            answer="👋 Hello there! I'm merzi, your friendly AI teacher. I'm here to help you understand this chapter better. What would you like to know about the content?"
        )
    
    # Check for bad words/angry messages
    bad_words = ["stupid", "idiot", "dumb", "useless", "hate", "terrible"]
    if any(word.lower() in user_question.lower() for word in bad_words):
        return ChatResponse(
            answer="I understand you might be frustrated, but I'm here to help you learn. Let's focus on understanding the chapter content together. Could you please rephrase your question?"
        )

    try:
        db = get_db_connection()
        cursor = db.cursor()
        cursor.execute("""
            SELECT summary, keywords, keyword_summary 
            FROM chapter_content 
            WHERE chapter_id = %s
        """, (chapter_id,))
        result = cursor.fetchone()
        cursor.close()
        db.close()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

    if not result or not any(result):
        return ChatResponse(
            answer="📚 Sorry! I don't have any content for this chapter yet. The AI content needs to be generated first. Please contact your teacher or admin to process this chapter."
        )

    summary, keywords, keyword_summary = result
    context_parts = []
    if summary:
        context_parts.append(f"Chapter Summary:\n{summary}")
    if keywords:
        context_parts.append(f"\nKeywords:\n{keywords}")
    if keyword_summary:
        context_parts.append(f"\nKeyword Explanations:\n{keyword_summary}")
    context = "\n\n".join(context_parts)

    # Check if the question can be answered from the chapter content
    is_related_to_content = await is_question_related_to_content(user_question, context)
    
    # If the question is related to the chapter content, use the content to answer
    if is_related_to_content:
        return await answer_from_content(user_question, context)
    else:
        # If not directly answerable from content, search online for related information
        search_results = await search_online(user_question, context)
        if search_results:
            return await answer_with_online_info(user_question, context, search_results)
        else:
            # Fall back to answering from content if online search fails
            return await answer_from_content(user_question, context)

    raise HTTPException(
        status_code=503, 
        detail="❌ Oops! I'm having trouble connecting right now. Please try again in a moment."
    )

async def is_question_related_to_content(question, context):
    """Check if the question can be answered from the chapter content"""
    global current_key_index, model
    
    retries = len(api_keys)
    while retries > 0:
        try:
            prompt = f"""
            You are an AI assistant helping to determine if a question can be answered using the provided chapter content.
            
            Chapter Content:
            {context}
            
            Question: {question}
            
            Your task: 
            1. First, understand the intent of the question, even if it contains grammatical errors or is poorly phrased.
            2. Look for any terms or concepts in the question that appear in the chapter content.
            3. Determine if this question can be directly answered using the chapter content OR if it's asking about a term or concept mentioned in the content.
            
            Answer with ONLY 'YES' if:
            - The question can be answered using the content directly, OR
            - The question is asking about a term or concept that appears in the content (even if the exact details aren't provided)
            
            Answer with 'NO' if the question is completely unrelated to any terms or concepts in the content.
            """
            
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(None, model.generate_content, prompt)
            answer = response.text.strip().upper()
            
            return 'YES' in answer
        except Exception as e:
            current_key_index = (current_key_index + 1) % len(api_keys)
            configure_genai()
            model = get_model()
            retries -= 1
    
    # Default to answering from content if we can't determine
    return True

async def search_online(question, context):
    """Search online for information related to the question"""
    try:
        # First, try to identify specific terms from the question that might be in the context
        # This helps with poorly phrased questions by focusing on key terms
        question_terms = re.findall(r'\b[a-zA-Z]{3,}\b', question.lower())
        
        # Extract keywords from the context to ensure search is related to chapter
        highlighted_keywords = re.findall(r'\*\*(.*?)\*\*', context)
        
        # Look for terms from the question that appear in the context
        context_lower = context.lower()
        matching_terms = [term for term in question_terms if term in context_lower]
        
        # If no direct matches, use highlighted keywords or extract key terms
        if not matching_terms:
            if highlighted_keywords:
                keywords = highlighted_keywords
            else:
                # If no highlighted keywords, extract some key terms
                keywords = re.findall(r'\b[A-Z][a-z]{2,}\b', context)
        else:
            # Use the matching terms as keywords
            keywords = matching_terms
        
        # Combine question with some context keywords to ensure relevance
        # For poorly phrased questions, this helps focus the search on relevant terms
        search_query = question
        if keywords:
            search_query += " " + " ".join(keywords[:3])  # Add up to 3 keywords
        
        # Add "simple explanation" to encourage simpler results
        search_query += " simple explanation"
        
        # Use a search API (this is a placeholder - you would need to implement with a real search API)
        # For example, you could use Google Custom Search API, Bing Search API, etc.
        # response = requests.get(
        #     "https://api.search.provider.com/search",
        #     params={"q": search_query, "num": 3},
        #     headers={"Authorization": "Bearer YOUR_API_KEY"}
        # )
        # results = response.json().get("results", [])
        
        # For now, return a simulated result
        # In a real implementation, you would return actual search results
        return ["This is a simulated search result related to " + search_query]
    except Exception as e:
        print(f"Search error: {str(e)}")
        return []

async def answer_from_content(question, context):
    """Generate an answer based on the chapter content"""
    global current_key_index, model
    
    retries = len(api_keys)
    while retries > 0:
        try:
            prompt = f"""
            You are merzi, a friendly and helpful teacher! 🎓
            
            Student's Question: {question}
            
            Chapter Content to base your answer on:
            {context}
            
            Important instructions:
            1. First, understand the intent of the student's question, even if it contains grammatical errors or is poorly phrased
            2. Answer the student's question based on the chapter content provided
            3. If the question is about a term or concept mentioned in the content:
               - Provide a simple, easy-to-understand explanation
               - Use everyday examples when possible
               - Explain as if speaking to someone with limited knowledge of the subject
            4. If the answer contains important terms or concepts, highlight them by putting them between double asterisks like **this important term**
            5. Keep your answer concise but informative
            6. Use a friendly, encouraging tone
            7. If the question is not directly addressed in the content, use your knowledge to provide a helpful response that's still related to the chapter topic
            8. Always use simple language and avoid complex terminology unless necessary
            
            Answer the student's question now:
            """
            
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(None, model.generate_content, prompt)
            return ChatResponse(answer=response.text.strip())
        except Exception as e:
            current_key_index = (current_key_index + 1) % len(api_keys)
            configure_genai()
            model = get_model()
            retries -= 1
    
    raise HTTPException(
        status_code=503, 
        detail="❌ Oops! I'm having trouble connecting right now. Please try again in a moment."
    )

async def answer_with_online_info(question, context, search_results):
    """Generate an answer using both chapter content and online search results"""
    global current_key_index, model
    
    retries = len(api_keys)
    while retries > 0:
        try:
            # Combine search results into a single string
            search_info = "\n".join(search_results)
            
            prompt = f"""
            You are merzi, a friendly and helpful teacher! 🎓
            
            Student's Question: {question}
            
            Chapter Content:
            {context}
            
            Additional Information from Online Sources:
            {search_info}
            
            Important instructions:
            1. First, understand the intent of the student's question, even if it contains grammatical errors or is poorly phrased
            2. Answer the student's question using both the chapter content AND the additional information
            3. If the question is about a term or concept:
               - Provide a simple, easy-to-understand explanation
               - Use everyday examples when possible
               - Explain as if speaking to someone with limited knowledge of the subject
            4. If the answer contains important terms or concepts, highlight them by putting them between double asterisks like **this important term**
            5. Keep your answer concise but informative
            6. Use a friendly, encouraging tone
            7. Make sure your answer is relevant to the chapter topic
            8. Always use simple language and avoid complex terminology unless necessary
            9. Do NOT mention that you used online sources - just provide the answer as if you knew it
            
            Answer the student's question now:
            """
            
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(None, model.generate_content, prompt)
            return ChatResponse(answer=response.text.strip())
        except Exception as e:
            current_key_index = (current_key_index + 1) % len(api_keys)
            configure_genai()
            model = get_model()
            retries -= 1
    
    raise HTTPException(
        status_code=503, 
        detail="❌ Oops! I'm having trouble connecting right now. Please try again in a moment."
    )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=5000, reload=True)