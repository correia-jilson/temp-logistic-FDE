Download data temp-logistic-FDE/data/source/data.txt

create EC2 instance

Setup Docker Desktop 
If existing: free up poer 1433
lsof -i :1433
docker rm -f legacy-mssql

docker run --platform linux/amd64 -e 'ACCEPT_EULA=Y' -e 'MSSQL_SA_PASSWORD=FdeEnterprisePass123!' -p 1433:1433 -v mssql-data:/var/opt/mssql --name legacy-mssql -d mcr.microsoft.com/mssql/server:2022-latest

Connect
In your app or a database tool like Azure Data Studio, DBeaver, or the VS Code MSSQL extension, use:

Server: localhost,1433
User: sa
Password: FdeEnterprisePass123!
If the tool asks about certificates, turn on "Trust server certificate".


pip install -r requirements.txt

python scripts/ingest_legacy_data.py

install ms sql by microsoft extension ==>VSC

<!-- Connect to Database -->



Next Phase 

https://app.pinecone.io/ > get api key
Use it in .env
run python scripts\ingest_sop_pinecone.py