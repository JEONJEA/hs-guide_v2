from dataclasses import dataclass
from hsu_guide.infrastructure.db import Database
from hsu_guide.infrastructure.ai import Models
from hsu_guide.retrieval.rules import Departments, FilterResolver
from hsu_guide.retrieval.store import SearchStore
from hsu_guide.links.service import OfficialLinks
from hsu_guide.chat.attendance import Attendance
from hsu_guide.chat.graph import ChatGraph
from hsu_guide.ingestion.chunking import Chunker
from hsu_guide.documents.store import DocumentStore
from hsu_guide.documents.service import Documents
from hsu_guide.documents.folder_sync import FolderSync


@dataclass
class Services:
    db: object
    chat: object
    documents: object
    models: object
    search: object
    resolver: object
    folder_sync: object = None


def build_services(settings):
    db = Database(settings)
    models = Models(settings)
    departments = Departments(settings)
    resolver = FilterResolver(departments)
    search = SearchStore(db, settings, departments)
    chat = ChatGraph(
        settings, resolver, search, models, OfficialLinks(db, settings), Attendance(db, settings)
    )
    documents = Documents(DocumentStore(db), Chunker(settings), models)
    return Services(db, chat, documents, models, search, resolver, FolderSync(documents, models, settings))
