"""Companies whose public job boards are searched by default, by the name in their careers URL.

Each board was read on 2026-12-23 and listed jobs in India or jobs open to remote applicants. A board that disappears is reported
and does not stop the others. Replace a list with GREENHOUSE_BOARDS, LEVER_BOARDS and so on in .env.
"""

GREENHOUSE = (
    # India-based, or with large teams in India
    "groww,razorpaysoftwareprivatelimited,druva,hackerrank,inmobi,observeai,highradius,cloudsek,sigmoid,zenoti,commerceiq,simpplr,glance,"
    "devrev,truefoundry,instawork,deepintent,seekout,yugabyte,purestorage,payoneer,okta,anaplan,smartsheet,celonis,fivetran,netskope,rubrik,"
    "appian,gleanwork,imc,scopely,zocdoc,turing,harnessinc,6sense,zuora,newrelic,twilio,zoominfo,sumologic,commvault,zscaler,"
    # Global, with some jobs in India or remote
    "stripe,gitlab,databricks,cloudflare,elastic,mongodb,datadog,coinbase,canonical,grafanalabs,toast,tide,anthropic,braze,flexport,airbnb,"
    "mixpanel,fourkites,project44,launchdarkly,neo4j,binance,figma,agoda,block,brave,contentstack,duolingo,fastly,labelbox,asana,bybit,"
    "cockroachlabs,dremio,invisible,lyft,mozilla,netlify,roblox,singlestore,starburst,salesloft,scaleai,storyblok,wikimedia,nebius,tenstorrent,"
    "togetherai,bitgo,bugcrowd,aviatrix,karat,abbyy,acryldata,appen,dominodatalab,aptoslabs,arizeai,hiddenlayer,lattice,nextroll,prolific,"
    "pubmatic,upwork,udacity,verkada"
)
LEVER = (
    "paytm,cred,meesho,zeta,mindtickle,hevodata,fampay,levelai,acceldata,kenko,nium,pocketfm,veeva,tala,outreach,pattern,moonpay,matillion,"
    "sysdig,jumpcloud,coupa,gohighlevel,sonatype,crypto,fi,fly,toptal,offchainlabs"
)
ASHBY = (
    "sarvam,atlan,plane,signoz,lyzr,ema,tekion,level-ai,spotdraft,metaforms,smallest,gigaml,notion,elevenlabs,supabase,posthog,snowflake,harvey,"
    "linear,n8n,airwallex,kong,openai,clickhouse,uipath,vultr,cognition,handshake,apollo,cerebras,amplitude,redis,deepgram,demandbase,writer,"
    "zapier,circle,railway,hackerone,encord,factory,paxos"
)
RIPPLING = "rippling,everstage,branch,esper,freshworks"
WORKABLE = ""  # off until a board has been read for real, for example "apna". Workable allows few requests, so keep the list short
