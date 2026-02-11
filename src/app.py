from flask import Flask, request
from dotenv import load_dotenv

load_dotenv()

from chroma import collection

app = Flask(__name__)

@app.route('/load', methods = ['POST'])
def load_data() -> bool:
    try:
        title:str = request.form.get('title')
        text:str = request.form.get('body')
        collection.add(
            ids=[title],
            documents=[text]
        )
        return True
    except Exception as e:
        return False

@app.route('/query', methods = ['GET'])
def query_data(kw:list, queries: list, ratios: list) -> str:
    ids = collection.query(
        query_texts=kw
    )["ids"]
    docs = collection.query(
        query_texts = [queries],
        ids = ids,
        n_results = max(ratios)
    )["documents"]
    res = []
    for i in range(len(ratios)):
        for j in range(ratios[i]):
            res.append(docs[i][j])
    res = '\n\n'.join(res)
    return res
