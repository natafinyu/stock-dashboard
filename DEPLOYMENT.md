# AWS Deployment Guide for wealthOS

## Prerequisites

1. AWS CLI installed and configured
2. Docker installed (for local testing)
3. PostgreSQL database (RDS or external like Neon, Supabase, Railway)

## Environment Variables

Set these environment variables in your deployment:

```bash
DATABASE_URL=postgresql://user:password@host:5432/dbname
ANTHROPIC_API_KEY=your_anthropic_api_key
FINNHUB_API_KEY=your_finnhub_api_key
```

---

## Option 1: AWS App Runner (Recommended - Simplest)

App Runner is the easiest way to deploy containerized applications on AWS.

### Step 1: Create PostgreSQL Database

Use Amazon RDS or a managed PostgreSQL service:

```bash
# Create RDS PostgreSQL instance
aws rds create-db-instance \
  --db-instance-identifier wealthos-db \
  --db-instance-class db.t3.micro \
  --engine postgres \
  --master-username wealthos \
  --master-user-password YOUR_SECURE_PASSWORD \
  --allocated-storage 20 \
  --publicly-accessible
```

Or use a managed service like:
- **Neon** (https://neon.tech) - Free tier available
- **Supabase** (https://supabase.com) - Free tier available
- **Railway** (https://railway.app) - Free tier available

### Step 2: Push to ECR

```bash
# Create ECR repository
aws ecr create-repository --repository-name wealthos

# Get login credentials
aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin YOUR_ACCOUNT_ID.dkr.ecr.us-east-1.amazonaws.com

# Build and push
docker build -t wealthos .
docker tag wealthos:latest YOUR_ACCOUNT_ID.dkr.ecr.us-east-1.amazonaws.com/wealthos:latest
docker push YOUR_ACCOUNT_ID.dkr.ecr.us-east-1.amazonaws.com/wealthos:latest
```

### Step 3: Create App Runner Service

Via AWS Console:
1. Go to AWS App Runner
2. Click "Create service"
3. Select "Container registry" → "Amazon ECR"
4. Select your image
5. Configure environment variables (DATABASE_URL, API keys)
6. Deploy

Or via CLI:
```bash
aws apprunner create-service \
  --service-name wealthos \
  --source-configuration '{
    "ImageRepository": {
      "ImageIdentifier": "YOUR_ACCOUNT_ID.dkr.ecr.us-east-1.amazonaws.com/wealthos:latest",
      "ImageRepositoryType": "ECR"
    }
  }' \
  --instance-configuration '{
    "Cpu": "1024",
    "Memory": "2048"
  }'
```

---

## Option 2: AWS Lightsail Containers

Lightsail is simpler and has predictable pricing.

### Step 1: Create Container Service

```bash
aws lightsail create-container-service \
  --service-name wealthos \
  --power small \
  --scale 1
```

### Step 2: Push Container

```bash
# Build locally
docker build -t wealthos .

# Push to Lightsail
aws lightsail push-container-image \
  --service-name wealthos \
  --label wealthos \
  --image wealthos:latest
```

### Step 3: Deploy

Create `lightsail-deployment.json`:
```json
{
  "containers": {
    "wealthos": {
      "image": ":wealthos.wealthos.latest",
      "ports": {
        "8000": "HTTP"
      },
      "environment": {
        "DATABASE_URL": "postgresql://user:pass@host:5432/db",
        "ANTHROPIC_API_KEY": "your_key",
        "FINNHUB_API_KEY": "your_key"
      }
    }
  },
  "publicEndpoint": {
    "containerName": "wealthos",
    "containerPort": 8000,
    "healthCheck": {
      "path": "/health"
    }
  }
}
```

Deploy:
```bash
aws lightsail create-container-service-deployment \
  --service-name wealthos \
  --cli-input-json file://lightsail-deployment.json
```

---

## Option 3: EC2 with Docker Compose

For more control and cost optimization.

### Step 1: Launch EC2 Instance

```bash
# Launch t3.micro (free tier eligible)
aws ec2 run-instances \
  --image-id ami-0c55b159cbfafe1f0 \
  --instance-type t3.micro \
  --key-name your-key-pair \
  --security-groups web-server
```

### Step 2: Install Docker

SSH into your instance and run:
```bash
sudo yum update -y
sudo yum install -y docker
sudo service docker start
sudo usermod -a -G docker ec2-user

# Install docker-compose
sudo curl -L "https://github.com/docker/compose/releases/latest/download/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
sudo chmod +x /usr/local/bin/docker-compose
```

### Step 3: Deploy

```bash
# Clone your repo or copy files
git clone your-repo
cd your-repo

# Create .env file
echo "ANTHROPIC_API_KEY=your_key" >> .env
echo "FINNHUB_API_KEY=your_key" >> .env

# Run with docker-compose
docker-compose up -d
```

---

## Local Testing with PostgreSQL

Test the PostgreSQL setup locally before deploying:

```bash
# Start services
docker-compose up -d

# Check logs
docker-compose logs -f app

# Access the app
open http://localhost:8000

# Check health
curl http://localhost:8000/health
```

---

## Database Migrations

The app auto-creates tables on startup. For a fresh PostgreSQL database:

1. Set `DATABASE_URL` environment variable
2. Start the application
3. Tables are created automatically via `init_database()`

---

## Monitoring

- **App Runner**: Built-in CloudWatch metrics and logs
- **Lightsail**: Container service metrics in console
- **EC2**: Set up CloudWatch agent for custom metrics

Health check endpoint: `GET /health`
- Returns database status and connection type
- Use for load balancer health checks

---

## Cost Estimates (Monthly)

| Service | Minimum Cost |
|---------|-------------|
| App Runner | ~$5-25 (pay per request) |
| Lightsail Container | ~$7 (small power) |
| EC2 t3.micro | Free tier / ~$8 |
| RDS PostgreSQL | ~$15 (db.t3.micro) |
| Neon/Supabase | Free tier available |

**Recommended for starting out**: App Runner + Neon PostgreSQL (can be nearly free with low traffic)
