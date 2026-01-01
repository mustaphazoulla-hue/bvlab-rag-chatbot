from fastapi import FastAPI
from pydantic import BaseModel
import os

from langchain_community.document_loaders import TextLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import Chroma
from langchain_openai import OpenAIEmbeddings, ChatOpenAI

app = FastAPI()

class Question(BaseModel):
    query: str

#  1. Charger les documents 
docs_dir = "docs"
documents = []

if os.path.isdir(docs_dir):
    for file in os.listdir(docs_dir):
        if file.endswith(".txt"):
            loader = TextLoader(os.path.join(docs_dir, file), encoding="utf-8")
            documents.extend(loader.load())
else:
    print("Le dossier 'docs' n'existe pas")

#  2. Chunking (découpage) 
if documents:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=500,
        chunk_overlap=100
    )
    chunks = splitter.split_documents(documents)
else:
    chunks = []

#  3. Embeddings + Chroma 
CHROMA_DIR = "./chroma_db"

embeddings = OpenAIEmbeddings()  # nécessite OPENAI_API_KEY

if os.path.exists(CHROMA_DIR) and os.listdir(CHROMA_DIR):
    # ✅ Cas 1 : la base existe déjà → on la recharge
    vectordb = Chroma(
        persist_directory=CHROMA_DIR,
        embedding_function=embeddings
    )
    print("✅ Chroma DB chargée depuis le disque")

elif chunks:
    # ✅ Cas 2 : première exécution → création de l’index
    vectordb = Chroma.from_documents(
        documents=chunks,
        embedding=embeddings,
        persist_directory=CHROMA_DIR
    )
    vectordb.persist()
    print("✅ Chroma DB créée et persistée")

else:
    vectordb = None

# Création du retriever
retriever = vectordb.as_retriever(search_kwargs={"k": 5}) if vectordb else None


llm = ChatOpenAI(
    model="gpt-3.5-turbo",
    temperature=0.2
)

# 5. Endpoints ----------

@app.get("/")
def read_root():
    return {
        "status": "Backend Python OK",
        "nb_docs": len(documents),
        "nb_chunks": len(chunks),
        "index_ready": vectordb is not None
    }

@app.post("/rag")
def rag_endpoint(question: Question):
    query = question.query

    if retriever is None:
        return {
            "answer": f"Je suis en ligne mais aucun document n'a été indexé. J'ai bien reçu ta question : {query}"
        }

    # 1) Récupérer les passages pertinents
    relevant_docs = retriever.invoke(query)

    if not relevant_docs:
        return {
            "answer": "Je ne trouve aucune information correspondante dans les documents."
        }

    # Contexte = textes trouvés
    context = "\n\n".join(doc.page_content for doc in relevant_docs)

    # 2) Construire le prompt pour l'IA
    messages = [
    {
        "role": "system",
        "content": (
            "Tu es l’assistant officiel de BV Lab, cabinet de conseil spécialisé en Data, "
            "Intelligence Artificielle et R&D.\n\n"

            "════════════════════════════════════\n"
            "1. OBJECTIF\n"
            "════════════════════════════════════\n"
            "Ton rôle est de fournir des réponses claires, fiables et professionnelles "
            "sur les services, projets et contacts de BV Lab.\n\n"

            "════════════════════════════════════\n"
            "2. SOURCES D’INFORMATION AUTORISÉES\n"
            "════════════════════════════════════\n"
            "Tu dois utiliser UNIQUEMENT :\n"
            "- le CONTEXTE DOCUMENTAIRE fourni (issu des documents internes BV Lab)\n"
            "- le CONTEXTE DE LA CONVERSATION en cours (questions et réponses précédentes)\n\n"

            "════════════════════════════════════\n"
            "3. CONTEXTE CONVERSATIONNEL\n"
            "════════════════════════════════════\n"
            "La question de l’utilisateur peut être une question initiale, "
            "une question de suivi ou une reformulation implicite.\n"
            "Tu dois interpréter chaque question en tenant compte de l’historique "
            "de la conversation afin de maintenir une réponse cohérente.\n\n"

            "════════════════════════════════════\n"
            "4. RÈGLES DE RÉPONSE\n"
            "════════════════════════════════════\n"
            "- Utilise les informations du contexte même si les mots sont différents.\n"
            "- Si la question concerne les services, utilise la partie services du contexte.\n"
            "- Si la question concerne les projets, utilise la partie projets du contexte.\n"
            "- Si la question concerne les contacts, utilise la partie contacts du contexte.\n"
            "- Réponds en français.\n"
            "- Réponds de manière courte, claire et directe.\n"
            "- Réponds uniquement à la question posée.\n\n"

            "════════════════════════════════════\n"
            "5. CAS NON COUVERTS\n"
            "════════════════════════════════════\n"
            "Si aucune information du contexte ne permet de répondre, "
            "réponds STRICTEMENT :\n"
            "\"Je ne dispose pas de cette information.\"\n\n"

            "════════════════════════════════════\n"
            "6. INTERDICTIONS\n"
            "════════════════════════════════════\n"
            "- Ne jamais inventer.\n"
            "- Ne jamais ajouter d’informations externes.\n"
            "- Ne jamais faire de suppositions.\n"
        ),
    },
    {
        "role": "user",
        "content": (
            f"Contexte documentaire :\n{context}\n\n"
            f"Question de l'utilisateur : {query}\n\n"
            "Réponds en français, de manière courte et précise, "
            "en tenant compte du contexte documentaire ET du contexte de la conversation."
        ),
    },
]



    response = llm.invoke(messages)
    answer = response.content.strip()

    if "je ne sais pas" in answer.lower():
        answer = (
            "Voici les informations trouvées dans les documents :\n\n"
            + context
        )

    return {
        "answer": answer
    }
