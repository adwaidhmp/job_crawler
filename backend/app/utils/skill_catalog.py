"""The skills offered in the search form, by group.

Skills that taxonomy.SKILLS knows are also recognised as requirements in job postings. The others are only looked up when someone picks them.
"""


def _names(text: str) -> tuple[str, ...]:
    return tuple(name.strip() for name in text.split(",") if name.strip())


SKILL_GROUPS: dict[str, tuple[str, ...]] = {
    "AI and machine learning": _names("""AI, Machine Learning, Deep Learning, Generative AI, LLMs, AI Agents, RAG, Prompt Engineering, NLP, Computer Vision, LangChain,
        LangGraph, LlamaIndex, Hugging Face, OpenAI API, Vector Databases, Fine-tuning, PyTorch, TensorFlow, Keras, scikit-learn, XGBoost, OpenCV,
        Reinforcement Learning, Speech Recognition, Recommendation Systems, MLOps, MLflow, CUDA, Statistics"""),
    "Programming languages": _names("""Python, Java, JavaScript, TypeScript, Go, C, C++, C#, PHP, Ruby, Rust, Kotlin, Swift, Scala, Dart, R, SQL, Bash, PowerShell, Perl,
        Elixir, Erlang, Haskell, Clojure, Lua, MATLAB, Groovy, Objective-C, Solidity, VBA, COBOL"""),
    "Backend": _names("""FastAPI, Django, Flask, Django REST Framework, SQLAlchemy, Pydantic, Celery, Node.js, Express, NestJS, Spring Boot, Hibernate, .NET, Entity Framework,
        Laravel, Symfony, CodeIgniter, WordPress, Drupal, Magento, Shopify, Ruby on Rails, REST APIs, GraphQL, gRPC, Microservices, WebSockets, OAuth, Prisma, Kafka, RabbitMQ"""),
    "Frontend": _names("""React, Next.js, Vue.js, Nuxt.js, Angular, Svelte, Redux, HTML, CSS, Sass, Tailwind CSS, Bootstrap, Material UI, jQuery, Three.js, Webpack, Vite,
        Storybook, Web Accessibility, Responsive Design"""),
    "Mobile": _names("Android, iOS, Flutter, React Native, SwiftUI, Jetpack Compose, Kotlin Multiplatform, Xamarin, Ionic"),
    "Databases": _names("""PostgreSQL, MySQL, MongoDB, Redis, SQLite, MariaDB, SQL Server, Oracle, PL/SQL, Elasticsearch, Cassandra, DynamoDB, Neo4j, Firebase, Supabase, ClickHouse, NoSQL"""),
    "Cloud and DevOps": _names("""AWS, AWS Lambda, Azure, Google Cloud, Docker, Kubernetes, Terraform, Ansible, Helm, Jenkins, GitHub Actions, GitLab CI, Azure DevOps, Argo CD, CI/CD,
        CloudFormation, Serverless, Linux, Windows Server, Git, Nginx, Prometheus, Grafana, Datadog, Splunk, Istio"""),
    "Data and analytics": _names("""Data Analysis, Data Science, Data Engineering, Pandas, NumPy, Matplotlib, Jupyter, Spark, Hadoop, Hive, Flink, Airflow, dbt, Databricks, ETL, Snowflake,
        BigQuery, Redshift, Data Modeling, Data Warehousing, Excel, Tableau, Power BI, Looker, Qlik, SAS, SPSS, A/B Testing, Google Analytics"""),
    "Testing": _names("""Manual Testing, Test Automation, API Testing, Performance Testing, Unit Testing, Selenium, Cypress, Playwright, Appium, Pytest, Jest, JUnit, TestNG, Cucumber, Postman, JMeter"""),
    "Security and networking": _names("""Penetration Testing, Vulnerability Management, Incident Response, Threat Modeling, SIEM, OWASP, Burp Suite, IAM, Active Directory, ISO 27001, SOC 2, Firewalls,
        Networking, TCP/IP, CCNA"""),
    "Embedded and engineering": _names("Embedded Systems, Embedded C, RTOS, IoT, Arduino, Raspberry Pi, PLC, Robotics, ROS, FPGA, Verilog, PCB Design, AutoCAD, SolidWorks, CATIA, Revit"),
    "Games and 3D": _names("Unity, Unreal Engine, Blender, Maya, 3D Modeling"),
    "Design": _names("""Figma, UI Design, UX Design, User Research, Wireframing, Prototyping, Design Systems, Usability Testing, Graphic Design, Motion Graphics, Video Editing, Photoshop, Illustrator,
        InDesign, After Effects, Premiere Pro, Adobe XD, Sketch, Canva, Webflow"""),
    "Product and projects": _names("""Agile, Scrum, Kanban, Jira, Confluence, Project Management, Product Management, Product Strategy, Roadmapping, Business Analysis, Stakeholder Management, Requirements Gathering, PMP"""),
    "Marketing and content": _names("""SEO, SEM, Google Ads, Meta Ads, PPC, Social Media, Content Marketing, Content Writing, Copywriting, Technical Writing, Email Marketing, Marketing Automation, Brand Management"""),
    "Sales and support": _names("""Business Development, Lead Generation, Cold Calling, B2B Sales, Negotiation, Account Management, Customer Success, Customer Support, Technical Support, CRM, Salesforce, HubSpot, Zoho,
        Zendesk, Freshdesk"""),
    "Finance and accounting": _names("""Accounting, Bookkeeping, Taxation, GST, Auditing, Financial Analysis, Financial Modeling, Budgeting, Forecasting, Risk Management, GAAP, IFRS, Tally, QuickBooks, Xero, Accounts Payable"""),
    "HR and operations": _names("""Recruiting, Payroll, Employee Relations, Performance Management, HR Policies, Supply Chain, Logistics, Procurement, Inventory Management, SAP, ServiceNow, SharePoint, Power Automate, Data Entry"""),
}

# Other spellings of the skills above that taxonomy.SKILLS does not know.
EXTRA_ALIASES: dict[str, tuple[str, ...]] = {
    "AI": ("artificial intelligence",), "Generative AI": ("gen ai", "genai"), "AI Agents": ("ai agent", "agentic ai", "agentic"), "Hugging Face": ("huggingface",),
    "OpenAI API": ("openai",), "Vector Databases": ("vector database", "vector db", "pinecone", "weaviate"), "Fine-tuning": ("fine tuning", "finetuning"),
    "Recommendation Systems": ("recommender systems", "recommendation engine"), "Speech Recognition": ("speech to text",), "Django REST Framework": ("drf",),
    "Nuxt.js": ("nuxt", "nuxtjs"), "Sass": ("scss",), "Material UI": ("mui",), "Three.js": ("threejs",), "Web Accessibility": ("wcag",), "OAuth": ("oauth2", "oauth 2.0"),
    "AWS Lambda": ("lambda functions",), "Argo CD": ("argocd",), "Data Analysis": ("data analytics",), "Data Warehousing": ("data warehouse",), "Data Modeling": ("data modelling",),
    "Manual Testing": ("manual qa",), "Performance Testing": ("load testing",), "IAM": ("identity and access management",), "Firewalls": ("firewall",), "IoT": ("internet of things",),
    "PLC": ("plc programming",), "Unreal Engine": ("unreal",), "3D Modeling": ("3d modelling",), "UI Design": ("ui/ux", "user interface design"), "UX Design": ("ui/ux", "user experience design"),
    "Meta Ads": ("facebook ads",), "PPC": ("pay per click",), "Auditing": ("audits",), "Accounts Payable": ("accounts receivable",), "Supply Chain": ("supply chain management",),
}
# Skills that are also ordinary words or names. They count only when capitalised.
CAPITAL_ONLY = {"bootstrap", "hive", "blender", "unity", "unreal", "maya", "vite", "flink", "ionic", "canva", "drupal", "sas", "ros", "iam", "xero", "ml"}
