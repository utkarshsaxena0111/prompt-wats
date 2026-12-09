import uvicorn
uvicorn.run('medsupply.api:app',host='127.0.0.1',port=8000,reload=True)
