"""
EduPredict AI - Weekly Subject-Wise Quiz Engine
Handles:
1. Monday-to-Sunday ISO weekly scheduling & deterministic quiz identifiers.
2. Subject-specific 10-question MCQ generation (Gemini LLM grounded in RAG materials + curated fallback bank).
3. Secure backend storage of correct answers (stripped from student quiz payload before submission).
4. Server-side grading, duplicate-submission prevention, and Poor (0-4) / Good (5-7) / Excellent (8-10) categorization.
5. Previous-week subject performance alerts with week-before comparison and weak-topic recommendations.
6. Persistent student quiz history in local JSON store + optional Firestore mirror.
"""

import os
import re
import json
import hashlib
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from rag_engine import _normalize_subject, _SUBJECT_CHUNKS, DEFAULT_SUBJECT_GUIDELINES
from llm_engine import _post_to_gemini_with_fallback, is_gemini_configured


CANONICAL_SUBJECTS = [
    "Data Structures & Algorithms",
    "Artificial Intelligence",
    "Cloud Computing",
]

SUBJECT_SLUG_ALIASES = {
    "dsa": "Data Structures & Algorithms",
    "data-structures-algorithms": "Data Structures & Algorithms",
    "data_structures_algorithms": "Data Structures & Algorithms",
    "data structures": "Data Structures & Algorithms",
    "data structures & algorithms": "Data Structures & Algorithms",
    "ai": "Artificial Intelligence",
    "artificial-intelligence": "Artificial Intelligence",
    "artificial_intelligence": "Artificial Intelligence",
    "artificial intelligence": "Artificial Intelligence",
    "cloud": "Cloud Computing",
    "cloud-computing": "Cloud Computing",
    "cloud_computing": "Cloud Computing",
    "cloud computing": "Cloud Computing",
    "dbms": "Database Management Systems",
    "database-management-systems": "Database Management Systems",
    "database management systems": "Database Management Systems",
}


def normalize_quiz_subject(subject: str) -> str:
    if not subject or not subject.strip():
        return "Data Structures & Algorithms"
    low = subject.strip().lower()
    if low in SUBJECT_SLUG_ALIASES:
        return SUBJECT_SLUG_ALIASES[low]
    if "dbms" in low or "database" in low:
        return "Database Management Systems"
    return _normalize_subject(subject)


def subject_to_slug(subject: str) -> str:
    norm = normalize_quiz_subject(subject)
    slug = re.sub(r"[^a-z0-9]+", "-", norm.lower()).strip("-")
    return slug or "subject"


def get_week_window(ref_date: Optional[date] = None) -> Dict[str, str]:
    """
    Computes the Monday-to-Sunday weekly period and adjacent week IDs.
    Uses ISO 8601 week numbering where Monday is weekday 0 and Sunday is weekday 6.
    """
    today = ref_date or datetime.now(timezone.utc).date()
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    iso_year, iso_week, _ = monday.isocalendar()

    prev_monday = monday - timedelta(days=7)
    prev_sunday = prev_monday + timedelta(days=6)
    p_year, p_week, _ = prev_monday.isocalendar()

    prior_monday = monday - timedelta(days=14)
    pr_year, pr_week, _ = prior_monday.isocalendar()

    return {
        "week_id": f"{iso_year}-W{iso_week:02d}",
        "week_start": monday.isoformat(),
        "week_end": sunday.isoformat(),
        "previous_week_id": f"{p_year}-W{p_week:02d}",
        "previous_week_start": prev_monday.isoformat(),
        "previous_week_end": prev_sunday.isoformat(),
        "prior_week_id": f"{pr_year}-W{pr_week:02d}",
    }


def categorize_score(score: int, total: int = 10) -> str:
    """Assigns performance category based on exact score thresholds (0-4 Poor, 5-7 Good, 8-10 Excellent)."""
    if total != 10 and total > 0:
        scaled = round((score / total) * 10)
    else:
        scaled = score
    if scaled <= 4:
        return "Poor"
    if scaled <= 7:
        return "Good"
    return "Excellent"


def _build_question(
    question: str,
    topic: str,
    a: str,
    b: str,
    c: str,
    d: str,
    correct: str,
    explanation: str,
) -> Dict[str, Any]:
    return {
        "question": question,
        "topic": topic,
        "options": {"A": a, "B": b, "C": c, "D": d},
        "correct_option": correct,
        "explanation": explanation,
    }


# Rich curated subject question banks (14+ MCQs each so weekly rotations vary cleanly across weeks)
CURATED_QUESTION_BANKS: Dict[str, List[Dict[str, Any]]] = {
    "Data Structures & Algorithms": [
        _build_question(
            "What is the worst-case time complexity of searching for a target value in a balanced Binary Search Tree (such as an AVL tree) with n nodes?",
            "Trees & Graphs",
            "O(1)",
            "O(log n)",
            "O(n)",
            "O(n log n)",
            "B",
            "A balanced BST maintains height O(log n), bounding search traversal steps logarithmically.",
        ),
        _build_question(
            "Which data structure is used internally to manage recursive function calls and return addresses?",
            "Stacks & Queues",
            "Queue",
            "Stack",
            "Min-Heap",
            "Hash Table",
            "B",
            "The call stack operates in Last-In-First-Out (LIFO) order to track active function frames.",
        ),
        _build_question(
            "Which graph traversal algorithm guarantees finding the shortest path in terms of edge count in an unweighted graph?",
            "Trees & Graphs",
            "Depth-First Search (DFS)",
            "Breadth-First Search (BFS)",
            "Topological Sort",
            "Preorder Traversal",
            "B",
            "BFS explores nodes level-by-level by edge distance from the source vertex.",
        ),
        _build_question(
            "In a Min-Heap stored as a 0-indexed array, which index holds the smallest element?",
            "Heaps & Priority Queues",
            "Index n - 1",
            "Index n // 2",
            "Index 0",
            "Index 1",
            "C",
            "By the Min-Heap property, the minimum element is always located at the root (index 0).",
        ),
        _build_question(
            "Which sorting algorithm guarantees O(n log n) worst-case time complexity without relying on pivot randomization?",
            "Sorting & Searching",
            "QuickSort",
            "Insertion Sort",
            "MergeSort",
            "Bubble Sort",
            "C",
            "MergeSort divides the array in half at every level and merges in linear time, guaranteeing O(n log n) worst-case.",
        ),
        _build_question(
            "What are the two defining properties of a problem solvable via Dynamic Programming?",
            "Dynamic Programming",
            "Divide and conquer with disjoint subproblems",
            "Optimal substructure and overlapping subproblems",
            "Greedy choice property and constant auxiliary space",
            "Acyclic edges and negative weights",
            "B",
            "Dynamic programming caches solutions to overlapping subproblems while building globally optimal solutions from optimal sub-solutions.",
        ),
        _build_question(
            "What is the time complexity of inserting a new node at the head of a singly linked list when a head pointer is maintained?",
            "Linked Lists & Arrays",
            "O(1)",
            "O(log n)",
            "O(n)",
            "O(n^2)",
            "A",
            "Updating the new node's next pointer and reassigning head requires constant time.",
        ),
        _build_question(
            "Which traversal of a Binary Search Tree yields its node values in ascending sorted order?",
            "Trees & Graphs",
            "Preorder traversal",
            "Postorder traversal",
            "Level-order traversal",
            "Inorder traversal",
            "D",
            "Inorder traversal visits Left -> Root -> Right, outputting BST keys in sorted order.",
        ),
        _build_question(
            "Which algorithm efficiently computes single-source shortest paths in a weighted graph with non-negative edge weights?",
            "Trees & Graphs",
            "Dijkstra's algorithm",
            "Kruskal's algorithm",
            "Floyd's cycle detection",
            "Kadane's algorithm",
            "A",
            "Dijkstra's greedy relaxation with a priority queue computes shortest paths when all edge weights are non-negative.",
        ),
        _build_question(
            "In hash tables, what does separate chaining do when two distinct keys hash to the same bucket index?",
            "Hashing & Complexity",
            "Rehashes the entire table immediately",
            "Stores colliding entries in a linked list or bucket structure at that slot",
            "Overwrites the older key permanently",
            "Probes linearly for the next empty slot",
            "B",
            "Separate chaining maintains a bucket list/chain at each hash index to store colliding keys.",
        ),
        _build_question(
            "What is the average-case time complexity of Binary Search on a sorted array of size n?",
            "Sorting & Searching",
            "O(n)",
            "O(n log n)",
            "O(log n)",
            "O(1)",
            "C",
            "Binary Search halves the remaining search interval at each comparison.",
        ),
        _build_question(
            "Which data structure supports near-constant O(alpha(n)) amortized union and connected-component queries?",
            "Advanced Data Structures",
            "Trie (Prefix Tree)",
            "Disjoint Set Union (Union-Find) with path compression",
            "Circular Queue",
            "Adjacency Matrix",
            "B",
            "Union-Find with union by rank/size and path compression achieves inverse Ackermann O(alpha(n)) amortized time.",
        ),
        _build_question(
            "Which data structure is best suited for implementing autocomplete prefix matching over a large dictionary of strings?",
            "Advanced Data Structures",
            "Min-Heap",
            "Doubly Linked List",
            "Trie (Prefix Tree)",
            "Circular Stack",
            "C",
            "A Trie shares common string prefixes along root-to-node paths, enabling O(L) prefix lookups.",
        ),
        _build_question(
            "In asymptotic notation, if an algorithm performs 3n^2 + 12n + 50 operations, what is its Big-O time complexity?",
            "Hashing & Complexity",
            "O(n)",
            "O(n log n)",
            "O(n^2)",
            "O(2^n)",
            "C",
            "Big-O drops constant coefficients and lower-order terms, retaining the dominant n^2 growth term.",
        ),
    ],
    "Artificial Intelligence": [
        _build_question(
            "In the A* search algorithm f(n) = g(n) + h(n), what condition guarantees that h(n) finds an optimal path in tree search?",
            "Heuristic Search",
            "h(n) must overestimate the true cost to reach the goal",
            "h(n) must be admissible (never overestimate true remaining cost)",
            "g(n) must always equal zero",
            "h(n) must equal random noise",
            "B",
            "An admissible heuristic never overestimates actual remaining path cost, ensuring A* optimality.",
        ),
        _build_question(
            "Which technique systematically splits data into k folds to evaluate model generalization and reduce evaluation variance?",
            "Model Evaluation",
            "Min-Max Scaling",
            "k-Fold Cross-Validation",
            "One-Hot Encoding",
            "Gradient Clipping",
            "B",
            "k-Fold Cross-Validation trains and validates across k disjoint splits so every sample is tested.",
        ),
        _build_question(
            "During neural network training, what is the primary purpose of the backpropagation algorithm?",
            "Neural Networks",
            "Sorting training labels alphabetically",
            "Computing gradients of the loss function with respect to network weights via the chain rule",
            "Deleting hidden layers after inference",
            "Increasing batch size dynamically",
            "B",
            "Backpropagation applies the calculus chain rule backward from the loss to compute parameter gradients.",
        ),
        _build_question(
            "Which regularization approach randomly zeroes out a fraction of neuron activations during training to reduce overfitting?",
            "Deep Learning & Regularization",
            "Dropout",
            "Batch Inference",
            "Label Encoding",
            "Grid Search",
            "A",
            "Dropout prevents co-adaptation of hidden units by randomly dropping activations each training step.",
        ),
        _build_question(
            "In game-playing AI, what is the goal of Alpha-Beta pruning inside a Minimax search tree?",
            "Heuristic Search",
            "To convert a regression tree into a neural net",
            "To eliminate branches that cannot affect the final Minimax decision",
            "To increase branching factor artificially",
            "To normalize pixel intensities",
            "B",
            "Alpha-Beta pruning safely skips subtrees guaranteed not to improve upon already-explored moves.",
        ),
        _build_question(
            "In Bayes' Theorem P(H|E) = P(E|H) * P(H) / P(E), what does P(H) represent?",
            "Probability & Foundations",
            "Posterior probability",
            "Prior probability of the hypothesis",
            "Likelihood of the evidence",
            "Marginal error rate",
            "B",
            "P(H) is the prior belief in hypothesis H before observing evidence E.",
        ),
        _build_question(
            "What distinguishes Support Vector Machines (SVM) when separating linearly separable classes?",
            "Supervised Learning",
            "Maximizing the margin between the separating hyperplane and nearest support vectors",
            "Minimizing tree depth to zero",
            "Clustering unlabeled vectors with k centroids",
            "Sampling weights from a uniform prior",
            "A",
            "SVM finds the maximum-margin hyperplane supported by the closest boundary data points.",
        ),
        _build_question(
            "Why are non-linear activation functions like ReLU essential in multi-layer neural networks?",
            "Neural Networks",
            "Without non-linearities, stacked linear layers collapse into a single linear transformation",
            "They remove the need for any loss function",
            "They guarantee zero training time",
            "They convert images directly to SQL tables",
            "A",
            "Composition of linear functions remains linear; non-linear activations let networks learn complex curves.",
        ),
        _build_question(
            "Which neural architecture relies on Self-Attention mechanisms to model relationships across sequence tokens in parallel?",
            "Deep Learning & Regularization",
            "Perceptron",
            "Transformer",
            "Naive Bayes",
            "K-Means",
            "B",
            "Transformers replace recurrence with multi-head self-attention to attend across all sequence positions directly.",
        ),
        _build_question(
            "What is the primary purpose of SHAP or LIME in applied Machine Learning systems?",
            "Explainable & Ethical AI",
            "Increasing GPU memory clock speed",
            "Explaining individual model predictions by quantifying feature contributions",
            "Compressing CSV datasets into zip archives",
            "Replacing missing values with zero",
            "B",
            "SHAP and LIME provide local/global feature attribution explanations for black-box model outputs.",
        ),
        _build_question(
            "Which activation function outputs values strictly in (0, 1), making it standard for binary classification outputs?",
            "Neural Networks",
            "Sigmoid",
            "Identity",
            "Argmax",
            "L2 Norm",
            "A",
            "The logistic sigmoid squashes real inputs smoothly into the probability range (0, 1).",
        ),
        _build_question(
            "If a Decision Tree achieves 99% training accuracy but only 62% test accuracy, what is occurring?",
            "Model Evaluation",
            "Underfitting",
            "Overfitting (high variance)",
            "Data normalization",
            "Gradient vanishing in linear regression",
            "B",
            "Memorizing training noise without generalizing to unseen test samples indicates overfitting.",
        ),
        _build_question(
            "Which technique tunes hyperparameters such as max_depth and learning_rate by exhaustively evaluating candidate combinations via CV?",
            "Supervised Learning",
            "GridSearchCV",
            "PCA",
            "DBSCAN",
            "One-Hot Encoding",
            "A",
            "GridSearchCV tests every combination in the parameter grid using cross-validation.",
        ),
        _build_question(
            "Which layer type in Convolutional Neural Networks (CNNs) slides learnable spatial filters across an image to detect local features?",
            "Deep Learning & Regularization",
            "Convolutional layer",
            "Embedding lookup table",
            "Hash bucket layer",
            "Softmax regression head",
            "A",
            "Convolutional layers apply shared spatial kernels to extract edges, textures, and hierarchical motifs.",
        ),
    ],
    "Cloud Computing": [
        _build_question(
            "Under the Cloud Shared Responsibility Model for IaaS (e.g., AWS EC2), who is responsible for patching the guest OS and application code?",
            "Cloud Architecture",
            "The cloud provider exclusively",
            "The customer",
            "The DNS registrar",
            "Only third-party CDNs",
            "B",
            "In IaaS, the provider secures the physical infrastructure and hypervisor, while the customer secures the guest OS, data, and applications.",
        ),
        _build_question(
            "In VPC networking, which component allows instances in a private subnet to initiate outbound internet downloads without receiving unsolicited inbound traffic?",
            "VPC & Networking",
            "Public Load Balancer",
            "NAT Gateway",
            "KMS Key Policy",
            "IAM Group",
            "B",
            "A NAT Gateway translates outbound private IP requests in a public subnet while blocking unsolicited inbound connections.",
        ),
        _build_question(
            "Which security principle dictates granting an IAM role only the minimal permissions required to perform its task?",
            "Cloud Security & IAM",
            "Security through obscurity",
            "Principle of Least Privilege",
            "Shared root credentials",
            "Multi-region replication",
            "B",
            "Least Privilege limits blast radius by ensuring identities hold only strictly necessary permissions.",
        ),
        _build_question(
            "Why are multi-stage Docker builds widely recommended for production containers?",
            "Containers & Docker",
            "They eliminate the need for Linux kernels",
            "They separate build-time toolchains from the final runtime stage, producing smaller and safer images",
            "They automatically provision Kubernetes clusters",
            "They convert containers into virtual machines",
            "B",
            "Multi-stage Dockerfiles copy only compiled artifacts into a slim runtime base image, shrinking image size and attack surface.",
        ),
        _build_question(
            "In Kubernetes, what resource automatically adjusts the number of running Pod replicas based on CPU utilization or custom metrics?",
            "Kubernetes Orchestration",
            "Ingress Controller",
            "Horizontal Pod Autoscaler (HPA)",
            "ConfigMap",
            "PersistentVolumeClaim",
            "B",
            "The Horizontal Pod Autoscaler scales Pod replica counts up or down according to observed load metrics.",
        ),
        _build_question(
            "Which cloud service category gives developers a managed runtime to deploy code without managing underlying OS patching or VM provisioning?",
            "Cloud Architecture",
            "IaaS (Infrastructure as a Service)",
            "PaaS (Platform as a Service)",
            "Bare-metal colocation",
            "Local desktop virtualization",
            "B",
            "PaaS abstracts away servers and OS management so teams focus on deploying application code.",
        ),
        _build_question(
            "In Kubernetes, what is the smallest deployable computing unit that encapsulates one or more tightly coupled containers?",
            "Kubernetes Orchestration",
            "Node",
            "Pod",
            "Namespace",
            "Subnet",
            "B",
            "A Pod wraps one or more co-located containers sharing network namespace and storage volumes.",
        ),
        _build_question(
            "What advantage do asynchronous message queues (like AWS SQS) provide in event-driven serverless architectures?",
            "Serverless & Event-Driven",
            "They couple microservices tightly through synchronous locks",
            "They decouple producers and consumers and absorb traffic spikes reliably",
            "They replace TLS encryption",
            "They force single-threaded execution across all regions",
            "B",
            "Queues buffer events asynchronously so downstream services scale and recover independently.",
        ),
        _build_question(
            "In Disaster Recovery planning, what does Recovery Time Objective (RTO) measure?",
            "Reliability & FinOps",
            "Maximum acceptable duration of downtime after an outage before service restoration",
            "Maximum acceptable amount of data loss measured in time",
            "Monthly cloud billing currency exchange rate",
            "Total container image layer count",
            "A",
            "RTO defines how quickly a system must be restored after failure; RPO defines acceptable data-loss window.",
        ),
        _build_question(
            "Which cloud practice aligns engineering usage with cost efficiency, right-sizing, and reserved/spot capacity optimization?",
            "Reliability & FinOps",
            "FinOps",
            "Monolithic clustering",
            "Port forwarding",
            "DNS poisoning",
            "A",
            "FinOps brings financial accountability and continuous cloud cost optimization to engineering teams.",
        ),
        _build_question(
            "Which AWS / cloud component acts as the entry-level reverse proxy routing external HTTP/HTTPS paths to backend Kubernetes Services?",
            "Kubernetes Orchestration",
            "Ingress",
            "IAM Role",
            "NAT Gateway",
            "DaemonSet",
            "A",
            "Kubernetes Ingress exposes HTTP/HTTPS routes from outside the cluster to internal Services.",
        ),
        _build_question(
            "How does Serverless computing (e.g., AWS Lambda) typically bill compute usage?",
            "Serverless & Event-Driven",
            "Fixed annual hardware lease regardless of traffic",
            "Pay-per-invocation and execution duration only while code runs",
            "Per physical rack unit rented",
            "Hourly minimum charge even when idle with zero invocations",
            "B",
            "FaaS/Serverless scales to zero when idle and charges based on requests and compute duration.",
        ),
        _build_question(
            "What is the primary purpose of Key Management Service (KMS) in cloud governance?",
            "Cloud Security & IAM",
            "Routing BGP packets between data centers",
            "Creating, managing, and rotating cryptographic keys for encryption at rest and in transit",
            "Compiling Dockerfiles",
            "Monitoring CPU temperature",
            "B",
            "KMS centralizes lifecycle control and access auditing for encryption keys.",
        ),
        _build_question(
            "Which VPC routing component allows resources in a public subnet to communicate directly with the public internet?",
            "VPC & Networking",
            "Internet Gateway (IGW)",
            "Security Group",
            "Volume Snapshot",
            "Secret Manager",
            "A",
            "An Internet Gateway attaches to a VPC and provides a route target for internet-routable traffic.",
        ),
    ],
    "Database Management Systems": [
        _build_question(
            "Which normal form eliminates partial dependencies of non-key attributes on a proper subset of a composite primary key?",
            "Normalization",
            "First Normal Form (1NF)",
            "Second Normal Form (2NF)",
            "Third Normal Form (3NF)",
            "Unnormalized Form",
            "B",
            "2NF requires 1NF plus full functional dependency on the entire candidate key.",
        ),
        _build_question(
            "In ACID transaction properties, what does 'Isolation' ensure?",
            "Transactions & Concurrency",
            "Committed changes survive power failure",
            "Concurrent transactions execute without interfering with each other's intermediate states",
            "Every column holds atomic values",
            "Primary keys allow NULL values",
            "B",
            "Isolation ensures concurrent transactions yield states equivalent to some serial execution.",
        ),
        _build_question(
            "Which data structure is most commonly used by relational databases (PostgreSQL, MySQL) for general range and equality indexes?",
            "Indexing & Storage",
            "B+ Tree",
            "Circular Queue",
            "Adjacency Matrix",
            "Stack",
            "A",
            "B+ Trees keep data sorted in leaf pages with high fan-out, supporting fast equality and range scans.",
        ),
        _build_question(
            "Which SQL clause filters grouped aggregate rows (such as COUNT(*) > 5) after GROUP BY?",
            "SQL Queries",
            "WHERE",
            "HAVING",
            "ORDER BY",
            "DISTINCT",
            "B",
            "WHERE filters individual rows before grouping, whereas HAVING filters groups after aggregation.",
        ),
        _build_question(
            "What anomaly occurs when a transaction reads uncommitted changes made by another concurrent transaction that later rolls back?",
            "Transactions & Concurrency",
            "Dirty Read",
            "Deadlock",
            "Cartesian Product",
            "Hash Collision",
            "A",
            "A dirty read occurs when uncommitted, transient data from another transaction is observed.",
        ),
        _build_question(
            "Which normal form removes transitive dependencies between non-prime attributes?",
            "Normalization",
            "1NF",
            "3NF",
            "Unnormalized",
            "Denormalized",
            "B",
            "Third Normal Form (3NF) removes transitive dependencies where non-key attributes depend on other non-key attributes.",
        ),
        _build_question(
            "Which SQL JOIN returns all rows from the left table and matched rows from the right table (or NULL if no match exists)?",
            "SQL Queries",
            "INNER JOIN",
            "LEFT OUTER JOIN",
            "CROSS JOIN",
            "INTERSECT",
            "B",
            "LEFT JOIN preserves every row of the left relation, filling unmatched right attributes with NULL.",
        ),
        _build_question(
            "What concurrency control protocol acquires locks only before use and releases no locks until after all locks are acquired?",
            "Transactions & Concurrency",
            "Two-Phase Locking (2PL)",
            "Round-Robin Scheduling",
            "Merge Sort",
            "Huffman Coding",
            "A",
            "Two-Phase Locking has a growing phase and a shrinking phase to guarantee conflict serializability.",
        ),
        _build_question(
            "What is the purpose of Write-Ahead Logging (WAL) in relational database engines?",
            "Recovery & Storage",
            "To skip schema validation",
            "To record modifications sequentially on durable storage before applying dirty pages, enabling crash recovery",
            "To duplicate tables across every client browser",
            "To remove primary key constraints",
            "B",
            "WAL guarantees Atomicity and Durability by flushing log records prior to data page updates.",
        ),
        _build_question(
            "Which relational integrity constraint enforces that a foreign key value must match an existing primary key in the referenced parent table (or be NULL)?",
            "Relational Model",
            "Referential Integrity",
            "Domain Aliasing",
            "Tuple Ordering",
            "Buffer Pooling",
            "A",
            "Referential integrity prevents dangling references between child and parent tables.",
        ),
        _build_question(
            "Which relational algebra operation extracts specific columns from a relation while eliminating duplicates?",
            "Relational Model",
            "Selection (sigma)",
            "Projection (pi)",
            "Cartesian Product",
            "Difference",
            "B",
            "Projection selects a vertical subset of attributes from a relation.",
        ),
        _build_question(
            "When two transactions each hold a lock the other needs to proceed, what condition arises?",
            "Transactions & Concurrency",
            "Deadlock",
            "Cache hit",
            "Normalization",
            "Checkpoint flush",
            "A",
            "A deadlock forms a wait-for cycle between concurrent transactions waiting on each other's locks.",
        ),
    ],
}


class QuizEngine:
    """
    Manages weekly quiz scheduling, LLM/curated MCQ generation, secure answer grading,
    previous-week performance alerts, and student quiz history.
    """

    def __init__(self, storage_path: Optional[str] = None):
        if storage_path is None:
            storage_path = os.path.join(os.path.dirname(__file__), "data", "quiz_store.json")
        self.storage_path = storage_path
        os.makedirs(os.path.dirname(self.storage_path), exist_ok=True)
        self._lock = threading.RLock()
        self.quizzes: Dict[str, Dict[str, Any]] = {}
        self.attempts: Dict[str, Dict[str, Any]] = {}
        self.load()

    def load(self):
        with self._lock:
            if os.path.exists(self.storage_path):
                try:
                    with open(self.storage_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        self.quizzes = data.get("quizzes", {})
                        self.attempts = data.get("attempts", {})
                except Exception as e:
                    print(f"[QuizEngine] Notice loading store: {e}")
                    self.quizzes = {}
                    self.attempts = {}

    def save(self):
        with self._lock:
            data = {
                "version": "1.0",
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "quizzes": self.quizzes,
                "attempts": self.attempts,
            }
            tmp_path = f"{self.storage_path}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, self.storage_path)

    def _sync_quiz_to_firestore(self, db: Any, quiz: Dict[str, Any]):
        if db is None:
            return
        try:
            db.collection("weekly_quizzes").document(quiz["quiz_id"]).set(quiz, merge=True)
        except Exception as e:
            print(f"[QuizEngine] Firestore quiz sync notice: {e}")

    def _sync_attempt_to_firestore(self, db: Any, attempt: Dict[str, Any]):
        if db is None:
            return
        try:
            doc_id = f"{attempt['student_id']}__{attempt['quiz_id']}"
            db.collection("quiz_attempts").document(doc_id).set(attempt, merge=True)
            db.collection("student_records").document(attempt["student_id"]).collection(
                "quiz_attempts"
            ).document(attempt["quiz_id"]).set(attempt, merge=True)
        except Exception as e:
            print(f"[QuizEngine] Firestore attempt sync notice: {e}")

    def _hydrate_from_firestore(self, db: Any, student_id: Optional[str] = None):
        if db is None:
            return
        try:
            if student_id:
                try:
                    from google.cloud.firestore_v1.base_query import FieldFilter
                    docs = db.collection("quiz_attempts").where(
                        filter=FieldFilter("student_id", "==", student_id)
                    ).stream()
                except Exception:
                    docs = db.collection("quiz_attempts").where("student_id", "==", student_id).stream()
                changed = False
                with self._lock:
                    for doc in docs:
                        d = doc.to_dict() or {}
                        qid = d.get("quiz_id")
                        if qid:
                            key = f"{student_id}__{qid}"
                            if key not in self.attempts:
                                self.attempts[key] = d
                                changed = True
                if changed:
                    self.save()
        except Exception as e:
            print(f"[QuizEngine] Firestore hydration notice: {e}")

    def _get_subject_context(self, subject: str) -> str:
        chunks = _SUBJECT_CHUNKS.get(subject) or []
        if not chunks and subject in DEFAULT_SUBJECT_GUIDELINES:
            chunks = [
                line.strip()
                for line in DEFAULT_SUBJECT_GUIDELINES[subject].splitlines()
                if line.strip()
            ]
        return "\n".join(f"- {c}" for c in chunks[:10])

    def _generate_questions_with_gemini(self, subject: str, week_id: str) -> Optional[List[Dict[str, Any]]]:
        if not is_gemini_configured():
            return None

        context = self._get_subject_context(subject)
        prompt = (
            f"You are an expert university instructor creating Week {week_id} assessment questions for the course '{subject}'.\n"
            "Generate EXACTLY 10 distinct, high-quality, non-trivial multiple-choice questions strictly relevant to this subject.\n\n"
            "REQUIREMENTS:\n"
            "1. Exactly 10 questions covering varied core topics of the subject.\n"
            "2. Each question MUST have 4 distinct options labeled A, B, C, and D.\n"
            "3. Exactly ONE correct_option ('A', 'B', 'C', or 'D').\n"
            "4. Include a concise 2-4 word 'topic' label (e.g., 'Trees & Graphs', 'Dynamic Programming', 'Backpropagation') and a 1-sentence 'explanation'.\n"
            "5. Stay 100% relevant to the subject; never ask about unrelated courses.\n\n"
            f"COURSE MATERIAL / SYLLABUS GUIDELINES:\n{context or f'Standard university syllabus for {subject}'}"
        )

        gen_config = {
            "temperature": 0.35,
            "maxOutputTokens": 2800,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": {
                    "questions": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "question": {"type": "STRING"},
                                "topic": {"type": "STRING"},
                                "option_a": {"type": "STRING"},
                                "option_b": {"type": "STRING"},
                                "option_c": {"type": "STRING"},
                                "option_d": {"type": "STRING"},
                                "correct_option": {"type": "STRING"},
                                "explanation": {"type": "STRING"},
                            },
                            "required": [
                                "question",
                                "topic",
                                "option_a",
                                "option_b",
                                "option_c",
                                "option_d",
                                "correct_option",
                                "explanation",
                            ],
                        },
                    }
                },
                "required": ["questions"],
            },
        }

        raw = _post_to_gemini_with_fallback(
            contents=[{"parts": [{"text": prompt}]}],
            generation_config=gen_config,
            timeout_seconds=22.0,
        )
        if not raw:
            return None

        try:
            if raw.startswith("```"):
                raw = raw.strip("`").removeprefix("json").strip()
            parsed = json.loads(raw)
            items = parsed.get("questions") if isinstance(parsed, dict) else None
            if not isinstance(items, list) or len(items) < 10:
                return None

            validated: List[Dict[str, Any]] = []
            seen_prompts = set()
            for item in items:
                q_text = str(item.get("question") or "").strip()
                topic = str(item.get("topic") or subject).strip()
                opts = {
                    "A": str(item.get("option_a") or "").strip(),
                    "B": str(item.get("option_b") or "").strip(),
                    "C": str(item.get("option_c") or "").strip(),
                    "D": str(item.get("option_d") or "").strip(),
                }
                correct = str(item.get("correct_option") or "").strip().upper()
                explanation = str(item.get("explanation") or "").strip()

                if (
                    not q_text
                    or q_text.lower() in seen_prompts
                    or any(not v for v in opts.values())
                    or len(set(opts.values())) < 4
                    or correct not in ("A", "B", "C", "D")
                ):
                    continue

                seen_prompts.add(q_text.lower())
                validated.append({
                    "id": f"q{len(validated) + 1}",
                    "question": q_text,
                    "topic": topic,
                    "options": opts,
                    "correct_option": correct,
                    "explanation": explanation or f"The correct answer is {correct}.",
                })
                if len(validated) == 10:
                    break

            return validated if len(validated) == 10 else None
        except Exception as e:
            print(f"[QuizEngine] Gemini MCQ parse error: {e}")
            return None

    def _select_curated_questions(self, subject: str, week_id: str) -> List[Dict[str, Any]]:
        """
        Deterministically selects 10 subject-specific questions from the curated bank
        rotated by week_id so different weeks offer different question subsets.
        """
        bank = CURATED_QUESTION_BANKS.get(subject)
        if not bank:
            # Generic academic bank fallback only if an unrecognized custom subject is used without Gemini
            bank = [
                _build_question(
                    f"Which core principle best strengthens conceptual mastery in {subject} (Concept {i + 1})?",
                    f"{subject} Foundations",
                    "Passive reading without solving practice exercises",
                    "Active recall, problem-solving, and structured revision of core principles",
                    "Skipping foundational prerequisite modules",
                    "Memorizing headers without analyzing edge cases",
                    "B",
                    f"Structured active problem-solving builds durable mastery in {subject}.",
                )
                for i in range(10)
            ]

        n = len(bank)
        seed_int = int(hashlib.sha256(f"{subject}::{week_id}".encode("utf-8")).hexdigest()[:8], 16)
        # Rotate cleanly across the bank while guaranteeing 10 distinct questions
        offset = seed_int % n
        step = 1 if n <= 10 else (seed_int % (n - 1)) + 1
        # Ensure step is coprime to n if n > 10 so we don't repeat indices
        import math
        while math.gcd(step, n) != 1:
            step += 1

        selected: List[Dict[str, Any]] = []
        for i in range(10):
            idx = (offset + i * step) % n
            item = bank[idx]
            selected.append({
                "id": f"q{i + 1}",
                "question": item["question"],
                "topic": item["topic"],
                "options": dict(item["options"]),
                "correct_option": item["correct_option"],
                "explanation": item["explanation"],
            })
        return selected

    def _sanitize_quiz_for_student(self, quiz: Dict[str, Any]) -> Dict[str, Any]:
        """Removes correct_option and explanation before sending an unsubmitted quiz to the client."""
        safe_questions = [
            {
                "id": q["id"],
                "question": q["question"],
                "topic": q["topic"],
                "options": q["options"],
            }
            for q in quiz["questions"]
        ]
        return {
            "quiz_id": quiz["quiz_id"],
            "subject_id": quiz["subject_id"],
            "subject": quiz["subject"],
            "week_id": quiz["week_id"],
            "week_start": quiz["week_start"],
            "week_end": quiz["week_end"],
            "total_questions": len(safe_questions),
            "generated_by": quiz.get("generated_by", "curated_bank"),
            "questions": safe_questions,
        }

    def get_or_create_weekly_quiz(
        self,
        subject: str,
        ref_date: Optional[date] = None,
        db: Any = None,
        allow_llm: bool = True,
    ) -> Dict[str, Any]:
        """
        Retrieves the unique weekly quiz for `(subject, current_week)` or generates & persists it once.
        Prevents duplicate quiz generation for the same Monday-to-Sunday period.
        """
        norm_subj = normalize_quiz_subject(subject)
        slug = subject_to_slug(norm_subj)
        week_info = get_week_window(ref_date)
        week_id = week_info["week_id"]
        quiz_id = f"{slug}__{week_id}"

        with self._lock:
            if quiz_id in self.quizzes:
                return self.quizzes[quiz_id]

        # Check Firestore first in case another instance generated this week's quiz
        if db is not None:
            try:
                doc = db.collection("weekly_quizzes").document(quiz_id).get()
                if doc.exists:
                    fb_quiz = doc.to_dict() or {}
                    if len(fb_quiz.get("questions") or []) == 10:
                        with self._lock:
                            self.quizzes[quiz_id] = fb_quiz
                            self.save()
                        return fb_quiz
            except Exception as e:
                print(f"[QuizEngine] Firestore quiz lookup notice: {e}")

        questions = self._generate_questions_with_gemini(norm_subj, week_id) if allow_llm else None
        generated_by = "gemini_rag" if questions else "curated_curriculum_bank"
        if not questions:
            questions = self._select_curated_questions(norm_subj, week_id)

        quiz = {
            "quiz_id": quiz_id,
            "subject_id": slug,
            "subject": norm_subj,
            "week_id": week_id,
            "week_start": week_info["week_start"],
            "week_end": week_info["week_end"],
            "created_at": datetime.now(timezone.utc).isoformat(),
            "generated_by": generated_by,
            "questions": questions,
        }

        with self._lock:
            if quiz_id in self.quizzes:
                return self.quizzes[quiz_id]
            self.quizzes[quiz_id] = quiz
            self.save()

        self._sync_quiz_to_firestore(db, quiz)
        return quiz

    def get_weekly_quiz_for_student(
        self,
        subject: str,
        student_id: str,
        ref_date: Optional[date] = None,
        db: Any = None,
    ) -> Dict[str, Any]:
        """Returns the sanitized current week's quiz plus submission status for `student_id`."""
        self._hydrate_from_firestore(db, student_id)
        quiz = self.get_or_create_weekly_quiz(subject, ref_date=ref_date, db=db)
        attempt_key = f"{student_id}__{quiz['quiz_id']}"

        with self._lock:
            existing_attempt = self.attempts.get(attempt_key)

        if existing_attempt:
            return {
                "already_submitted": True,
                "quiz": self._sanitize_quiz_for_student(quiz),
                "result": existing_attempt,
            }

        return {
            "already_submitted": False,
            "quiz": self._sanitize_quiz_for_student(quiz),
            "result": None,
        }

    def _build_result_narrative(
        self,
        subject: str,
        score: int,
        category: str,
        weak_topics: List[str],
    ) -> Tuple[str, str]:
        if weak_topics:
            weak_str = ", ".join(weak_topics[:3])
        else:
            weak_str = "advanced application problems"

        if category == "Poor":
            explanation = (
                f"You scored {score}/10 in {subject}, placing your result in the Poor category. "
                "Several foundational concepts need focused revision before attempting timed exams."
            )
            recommendation = (
                f"Your performance in {subject} needs improvement. Focus on revising {weak_str}."
            )
        elif category == "Good":
            explanation = (
                f"You scored {score}/10 in {subject}, placing your result in the Good category. "
                "You have a solid grasp of the basics with room to sharpen a few topics."
            )
            recommendation = (
                f"Good progress in {subject}! To reach Excellent, review {weak_str}."
            )
        else:
            explanation = (
                f"You scored {score}/10 in {subject}, achieving the Excellent category! "
                "Your conceptual accuracy across this week's modules is very strong."
            )
            if weak_topics:
                recommendation = (
                    f"Great work! You performed excellently in {subject}. Briefly polish {weak_str} to aim for 10/10."
                )
            else:
                recommendation = (
                    f"Great work! You performed excellently in {subject} this week. Keep it up."
                )
        return explanation, recommendation

    def submit_quiz(
        self,
        quiz_id: str,
        student_id: str,
        answers: Dict[str, str],
        db: Any = None,
        submitted_at_override: Optional[datetime] = None,
    ) -> Tuple[int, Dict[str, Any]]:
        """
        Grades `answers` strictly on the backend, prevents duplicate submissions,
        calculates score/category/weak topics, and persists the immutable attempt.
        Returns `(http_status_code, payload)`.
        """
        if not student_id or not student_id.strip():
            return 400, {"detail": "student_id is required."}

        self._hydrate_from_firestore(db, student_id)

        with self._lock:
            quiz = self.quizzes.get(quiz_id)

        if quiz is None and db is not None:
            try:
                doc = db.collection("weekly_quizzes").document(quiz_id).get()
                if doc.exists:
                    quiz = doc.to_dict()
                    with self._lock:
                        self.quizzes[quiz_id] = quiz
            except Exception:
                pass

        if quiz is None:
            return 404, {"detail": f"Weekly quiz '{quiz_id}' not found."}

        attempt_key = f"{student_id}__{quiz_id}"
        with self._lock:
            if attempt_key in self.attempts:
                return 409, {
                    "detail": "You have already submitted this weekly quiz. Multiple submissions are not allowed.",
                    "existing_result": self.attempts[attempt_key],
                }

        questions = quiz["questions"]
        if not isinstance(answers, dict) or not answers:
            return 400, {"detail": "Submitted answers cannot be empty."}

        valid_ids = {q["id"] for q in questions}
        unknown_ids = set(answers.keys()) - valid_ids
        if unknown_ids:
            return 400, {"detail": f"Invalid question IDs in submission: {sorted(unknown_ids)}"}

        missing_ids = [q["id"] for q in questions if q["id"] not in answers]
        if missing_ids:
            return 400, {"detail": f"Please answer all 10 questions before submitting. Missing: {missing_ids}"}

        normalized_answers: Dict[str, str] = {}
        for qid, choice in answers.items():
            c = str(choice or "").strip().upper()
            if c not in ("A", "B", "C", "D"):
                return 400, {"detail": f"Invalid option '{choice}' for {qid}. Must be A, B, C, or D."}
            normalized_answers[qid] = c

        # Server-side grading
        score = 0
        weak_topic_counts: Dict[str, int] = {}
        strong_topic_set: List[str] = []
        question_results: List[Dict[str, Any]] = []

        for q in questions:
            qid = q["id"]
            student_ans = normalized_answers[qid]
            correct_ans = q["correct_option"]
            is_correct = student_ans == correct_ans
            topic = q.get("topic") or quiz["subject"]

            if is_correct:
                score += 1
                if topic not in strong_topic_set:
                    strong_topic_set.append(topic)
            else:
                weak_topic_counts[topic] = weak_topic_counts.get(topic, 0) + 1

            question_results.append({
                "id": qid,
                "question": q["question"],
                "topic": topic,
                "options": q["options"],
                "student_answer": student_ans,
                "correct_answer": correct_ans,
                "is_correct": is_correct,
                "explanation": q.get("explanation", ""),
            })

        total_questions = len(questions)
        incorrect_count = total_questions - score
        percentage = round((score / total_questions) * 100.0, 1) if total_questions else 0.0
        category = categorize_score(score, total_questions)
        weak_topics = [
            t for t, _ in sorted(weak_topic_counts.items(), key=lambda x: x[1], reverse=True)
        ]

        explanation, recommendation = self._build_result_narrative(
            subject=quiz["subject"],
            score=score,
            category=category,
            weak_topics=weak_topics,
        )

        now_dt = submitted_at_override or datetime.now(timezone.utc)
        attempt_record = {
            "attempt_id": f"att_{hashlib.sha256(attempt_key.encode()).hexdigest()[:12]}",
            "student_id": student_id,
            "subject_id": quiz["subject_id"],
            "subject": quiz["subject"],
            "quiz_id": quiz_id,
            "week_id": quiz["week_id"],
            "week_start": quiz["week_start"],
            "week_end": quiz["week_end"],
            "submitted_answers": normalized_answers,
            "question_results": question_results,
            "score": score,
            "total_questions": total_questions,
            "correct_count": score,
            "incorrect_count": incorrect_count,
            "percentage": percentage,
            "category": category,
            "weak_topics": weak_topics,
            "strong_topics": [t for t in strong_topic_set if t not in weak_topics],
            "explanation": explanation,
            "recommendation_message": recommendation,
            "attempt_date": now_dt.date().isoformat(),
            "submitted_at": now_dt.isoformat(),
        }

        with self._lock:
            if attempt_key in self.attempts:
                return 409, {
                    "detail": "You have already submitted this weekly quiz.",
                    "existing_result": self.attempts[attempt_key],
                }
            self.attempts[attempt_key] = attempt_record
            self.save()

        self._sync_attempt_to_firestore(db, attempt_record)
        return 200, attempt_record

    def _get_student_subject_attempts(self, student_id: str, subject: str) -> List[Dict[str, Any]]:
        norm_subj = normalize_quiz_subject(subject)
        with self._lock:
            matched = [
                a for a in self.attempts.values()
                if a.get("student_id") == student_id
                and normalize_quiz_subject(a.get("subject", "")) == norm_subj
            ]
        matched.sort(key=lambda a: (a.get("week_id", ""), a.get("submitted_at", "")), reverse=True)
        return matched

    def get_previous_week_alert(
        self,
        subject: str,
        student_id: str,
        ref_date: Optional[date] = None,
        db: Any = None,
    ) -> Dict[str, Any]:
        """
        Builds the previous week's performance alert for `(student_id, subject)`:
        - Completed previous week: score, category, weak-topic recommendation, comparison with week before.
        - Missed previous week (quiz existed or student had prior history): explicit missed notice + comparison.
        - No previous quiz/history at all: `has_alert = False` so UI hides the alert card.
        """
        self._hydrate_from_firestore(db, student_id)
        norm_subj = normalize_quiz_subject(subject)
        slug = subject_to_slug(norm_subj)
        week_info = get_week_window(ref_date)
        current_week_id = week_info["week_id"]
        prev_week_id = week_info["previous_week_id"]
        prior_week_id = week_info["prior_week_id"]

        all_attempts = self._get_student_subject_attempts(student_id, norm_subj)
        prev_attempt = next((a for a in all_attempts if a.get("week_id") == prev_week_id), None)

        # Look for an earlier attempt (strictly prior to previous week) for trend comparison
        prior_candidates = [a for a in all_attempts if a.get("week_id", "") < prev_week_id]
        week_before_attempt = (
            next((a for a in prior_candidates if a.get("week_id") == prior_week_id), None)
            or (prior_candidates[0] if prior_candidates else None)
        )

        prev_quiz_id = f"{slug}__{prev_week_id}"
        with self._lock:
            prev_quiz_existed = prev_quiz_id in self.quizzes

        if not prev_quiz_existed and db is not None:
            try:
                if db.collection("weekly_quizzes").document(prev_quiz_id).get().exists:
                    prev_quiz_existed = True
            except Exception:
                pass

        has_earlier_history = any(a.get("week_id", "") < current_week_id for a in all_attempts)

        if prev_attempt is not None:
            comparison = None
            if week_before_attempt is not None:
                delta = prev_attempt["score"] - week_before_attempt["score"]
                pct_delta = round(prev_attempt["percentage"] - week_before_attempt["percentage"], 1)
                trend = "improved" if delta > 0 else ("declined" if delta < 0 else "unchanged")
                sign = "+" if delta > 0 else ""
                comparison = {
                    "prior_week_id": week_before_attempt["week_id"],
                    "prior_score": week_before_attempt["score"],
                    "prior_category": week_before_attempt["category"],
                    "score_delta": delta,
                    "percentage_delta": pct_delta,
                    "trend": trend,
                    "summary": (
                        f"{sign}{delta} mark(s) ({sign}{pct_delta}%) vs {week_before_attempt['week_id']} "
                        f"({week_before_attempt['score']}/10, {week_before_attempt['category']})"
                    ),
                }

            return {
                "has_alert": True,
                "status": "completed",
                "subject": norm_subj,
                "subject_id": slug,
                "week_id": prev_week_id,
                "week_start": week_info["previous_week_start"],
                "week_end": week_info["previous_week_end"],
                "previous_score": prev_attempt["score"],
                "total_questions": prev_attempt["total_questions"],
                "percentage": prev_attempt["percentage"],
                "category": prev_attempt["category"],
                "weak_topics": prev_attempt.get("weak_topics", []),
                "message": prev_attempt["recommendation_message"],
                "comparison": comparison,
            }

        if prev_quiz_existed or has_earlier_history:
            comparison = None
            if week_before_attempt is not None:
                comparison = {
                    "prior_week_id": week_before_attempt["week_id"],
                    "prior_score": week_before_attempt["score"],
                    "prior_category": week_before_attempt["category"],
                    "score_delta": None,
                    "percentage_delta": None,
                    "trend": "missed",
                    "summary": (
                        f"Last completed before that: {week_before_attempt['week_id']} "
                        f"({week_before_attempt['score']}/10, {week_before_attempt['category']})"
                    ),
                }

            return {
                "has_alert": True,
                "status": "missed",
                "subject": norm_subj,
                "subject_id": slug,
                "week_id": prev_week_id,
                "week_start": week_info["previous_week_start"],
                "week_end": week_info["previous_week_end"],
                "previous_score": None,
                "total_questions": 10,
                "percentage": None,
                "category": "Missed",
                "weak_topics": [],
                "message": (
                    f"You did not attempt last week's {norm_subj} quiz ({prev_week_id}). "
                    "Complete this week's quiz to stay on track."
                ),
                "comparison": comparison,
            }

        return {
            "has_alert": False,
            "status": "no_previous_result",
            "subject": norm_subj,
            "subject_id": slug,
            "week_id": prev_week_id,
        }

    def get_subjects_overview(
        self,
        student_id: str,
        subjects: Optional[List[str]] = None,
        ref_date: Optional[date] = None,
        db: Any = None,
    ) -> Dict[str, Any]:
        """
        Returns current week quiz availability/completion status and previous-week alerts
        for every subject associated with `student_id`.
        """
        self._hydrate_from_firestore(db, student_id)
        week_info = get_week_window(ref_date)
        current_week_id = week_info["week_id"]

        target_subjects: List[str] = []
        for s in (subjects or CANONICAL_SUBJECTS):
            norm = normalize_quiz_subject(s)
            if norm not in target_subjects:
                target_subjects.append(norm)

        # Include any extra subjects the student already attempted previously
        with self._lock:
            for a in self.attempts.values():
                if a.get("student_id") == student_id:
                    s_norm = normalize_quiz_subject(a.get("subject", ""))
                    if s_norm not in target_subjects:
                        target_subjects.append(s_norm)

        subject_cards: List[Dict[str, Any]] = []
        previous_alerts: List[Dict[str, Any]] = []

        for subj in target_subjects:
            slug = subject_to_slug(subj)
            quiz_id = f"{slug}__{current_week_id}"
            attempt_key = f"{student_id}__{quiz_id}"

            with self._lock:
                attempt = self.attempts.get(attempt_key)

            prev_alert = self.get_previous_week_alert(subj, student_id, ref_date=ref_date, db=db)
            if prev_alert.get("has_alert"):
                previous_alerts.append(prev_alert)

            subject_cards.append({
                "subject": subj,
                "subject_id": slug,
                "quiz_id": quiz_id,
                "week_id": current_week_id,
                "week_start": week_info["week_start"],
                "week_end": week_info["week_end"],
                "total_questions": 10,
                "status": "completed" if attempt else "available",
                "attempted": attempt is not None,
                "score": attempt["score"] if attempt else None,
                "percentage": attempt["percentage"] if attempt else None,
                "category": attempt["category"] if attempt else None,
                "submitted_at": attempt["submitted_at"] if attempt else None,
                "previous_week_alert": prev_alert,
            })

        return {
            "status": "success",
            "student_id": student_id,
            "current_week": {
                "week_id": current_week_id,
                "week_start": week_info["week_start"],
                "week_end": week_info["week_end"],
            },
            "subjects": subject_cards,
            "previous_week_alerts": previous_alerts,
        }

    def get_student_history(
        self,
        student_id: str,
        subject: Optional[str] = None,
        db: Any = None,
    ) -> Dict[str, Any]:
        """Returns chronological quiz history and progress analytics strictly for `student_id`."""
        self._hydrate_from_firestore(db, student_id)
        norm_filter = normalize_quiz_subject(subject) if subject else None

        with self._lock:
            rows = [
                a for a in self.attempts.values()
                if a.get("student_id") == student_id
                and (norm_filter is None or normalize_quiz_subject(a.get("subject", "")) == norm_filter)
            ]

        rows.sort(key=lambda a: (a.get("week_id", ""), a.get("submitted_at", "")), reverse=True)

        category_counts = {"Poor": 0, "Good": 0, "Excellent": 0}
        for r in rows:
            cat = r.get("category")
            if cat in category_counts:
                category_counts[cat] += 1

        avg_score = round(sum(r.get("score", 0) for r in rows) / len(rows), 2) if rows else 0.0
        avg_pct = round(sum(r.get("percentage", 0.0) for r in rows) / len(rows), 1) if rows else 0.0

        return {
            "status": "success",
            "student_id": student_id,
            "subject_filter": norm_filter,
            "total_attempts": len(rows),
            "average_score": avg_score,
            "average_percentage": avg_pct,
            "category_counts": category_counts,
            "history": rows,
        }


# Singleton instance used by FastAPI endpoints
quiz_engine = QuizEngine()
