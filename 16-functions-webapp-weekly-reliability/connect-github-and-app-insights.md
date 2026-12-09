# Case 16 · Connect GitHub and check Application Insights, screen by screen

Case 16 needs two connections before its first report: read access to **one GitHub repository** through **Code access**, and the agent's own read of **Application Insights**. This page shows each screen in order. Use it with step 2 of [Configure the specialist](README.md#configure-the-specialist).

**About the screenshots.** They were captured on 9 December 2026 in a lab agent, with the portal in English. Names are replaced with Contoso examples and identifiers are covered with dark bars. Nothing was created or saved during the capture: forms were filled in and then cancelled. When a screen shows a state the lab already had (the token, the connection, the saved repository, the chat cards), its caption says so. Red numbers mark what to click or check, in order.

**Contents:** [Before you start](#before-you-start) · [1. GitHub App](#1-github-app-organization-repositories) · [2. Fine-grained token](#2-fine-grained-personal-access-token) · [3. Code access](#3-connect-the-repository-in-code-access) · [4. Check the code read](#4-check-that-the-agent-can-read-the-code) · [5. Logs connector](#5-logs-connector-open-it-but-do-not-save-it) · [6. Check the telemetry read](#6-check-the-agents-own-read-of-application-insights)

## Before you start

- Your user has **SRE Agent Administrator**, or **SRE Agent Author** + **SRE Agent Standard User**, on the agent ([user roles](https://learn.microsoft.com/azure/sre-agent/user-roles)).
- One approved repository, and someone allowed to create a GitHub App or a fine-grained token for it.
- The agent's reporting identity has **Monitoring Reader** on the Application Insights component ([Permissions and connections](README.md#permissions-and-connections)).

Choose how the agent signs in to GitHub:

| Method | Use it when | What to know |
|---|---|---|
| **GitHub App** ([section 1](#1-github-app-organization-repositories)) | The repository belongs to an organization. Required on GitHub Enterprise Cloud (`*.ghe.com`). | Contents and Metadata read-only, installed on one repository. Its private key stays in Key Vault. |
| **Fine-grained personal access token** ([section 2](#2-fine-grained-personal-access-token)) | `github.com`, if your organization allows these tokens. The lab used this method. | One repository, Contents and Metadata read-only. It expires, so someone must renew it. |
| **OAuth** | Not used in this case. | It connects with the GitHub access of the person who signs in. |

Never paste a token or a private key in the chat, the Python tool, the report or a repository. [Code access methods](https://learn.microsoft.com/azure/sre-agent/connect-code-service)

## 1. GitHub App (organization repositories)

**What you do and why:** you register an App that can only read code, so the agent does not depend on a person's account. For an organization repository, start from the organization's settings.

### 1.1 Start a new App

![GitHub Developer settings with GitHub Apps selected and the New GitHub App button](images/setup/01-github-app-new.png)

**1** *Settings › Developer settings* · **2** *GitHub Apps* · **3** *New GitHub App*.

### 1.2 Name it

![Create GitHub App form with the App name and the Homepage URL](images/setup/02-github-app-name.png)

**1** App name, for example `contoso-sre-code-reader` · **2** *Homepage URL*: `https://sre.azure.com`.

### 1.3 Turn off the webhook

![Webhook section with Active cleared and Repository permissions ready to expand](images/setup/03-github-app-webhook-off.png)

**1** Clear *Active* under *Webhook*: the agent does not use webhooks · **2** Expand *Repository permissions*.

### 1.4 Contents: read-only

![Repository permissions list with Contents set to Read-only](images/setup/04-github-app-contents-read-only.png)

**1** *Contents* · **2** *Read-only*.

### 1.5 Metadata: read-only

![Metadata permission marked Mandatory with Read-only access](images/setup/05-github-app-metadata-read-only.png)

**1** *Metadata* is mandatory · **2** Its access is *Read-only*. Leave every other permission at *No access*.

### 1.6 Where the App can be installed

![Where can this GitHub App be installed, with Only on this account disabled and This enterprise as the only option](images/setup/06-github-app-install-scope.png)

**1** *Only on this account* · **2** *This enterprise*.

Learn recommends **Only on this account**. In the lab, the GitHub account was an Enterprise Managed User account, so that option was disabled (1) and *This enterprise* was the only choice (2). We stopped there instead of making the App available to the whole enterprise. If you see the same, ask the organization owner to create the App in the organization.

### 1.7 After the App exists (not shown here)

The lab created no App, so these steps have no screenshots. [Full steps on Learn](https://learn.microsoft.com/azure/sre-agent/connect-github-enterprise-cloud)

1. Copy the App's **Client ID**. Install the App on **Only select repositories** and choose the approved repository.
2. Generate a private key and import it into Key Vault as an RSA **key** (not a secret) with **Sign** enabled. GitHub downloads a PEM file; convert it to PKCS#8 before you import it, then delete the local files.
3. Give the identity that the agent uses for Key Vault (system-assigned by default) **Key Vault Crypto User** on that key only.
4. In [section 3](#3-connect-the-repository-in-code-access), step 3.3, choose **Use your GitHub App**. Enter the Client ID and the key's `/keys/` URI, then click **Connect**. You should see **Connected as GitHub App**. Continue with step 3.5.

## 2. Fine-grained personal access token

**What you do and why:** you create a token that can only read one repository. Your organization decides whether these tokens are allowed and how long they last.

### 2.1 Open fine-grained tokens

![Fine-grained personal access tokens page with Generate new token](images/setup/07-pat-fine-grained-tokens.png)

**1** *Developer settings › Personal access tokens › Fine-grained tokens* · **2** *Generate new token*.

### 2.2 Name, owner and expiration

![New fine-grained token form with name, description, resource owner and expiration](images/setup/08-pat-name-expiration.png)

**1** Token name, for example `sre-agent-code-read` · **2** What it is for · **3** *Resource owner*: the owner of the repository · **4** *Expiration*. Your organization can cap it; in the lab the limit was 8 days.

### 2.3 One repository only

![Repository access with Only select repositories and one repository ticked](images/setup/09-pat-one-repository.png)

**1** *Only select repositories* · **2** *Select repositories* · **3** Tick only the approved repository.

### 2.4 Read-only permissions

![Permissions with Contents and Metadata set to Read-only](images/setup/10-pat-permissions.png)

**1** *Add permissions* · **2** *Contents*: *Read-only* · **3** *Metadata*: *Read-only* (required).

### 2.5 Review and generate

![GitHub summary before generating the token: two read-only permissions for one repository](images/setup/11-pat-review.png)

**1** The summary: the token works immediately and shows its expiry date · **2** *2 permissions for 1 repository*, both *Read-only* · **3** *Generate token* · **4** *Cancel*, used for this capture.

**Expected result:** after **Generate token**, GitHub shows the token value **once**. Copy it straight into step 3.3. Do not save it in a file or a chat.

### 2.6 The token afterwards

![Token detail page: name, creation and expiry dates, one repository and read access to code and metadata](images/setup/12-pat-details.png)

**1** Name and description · **2** Creation and expiry dates · **3** *Repository access*: one repository · **4** *Repository permissions*: read access to code and metadata.

This is the lab token's detail page. Renew the token before it expires.

## 3. Connect the repository in Code access

**What you do and why:** you register the repository with the agent so that it can read the code during an investigation.

### 3.1 Add a repository

![Code access configuration with the GitHub tab and Add repository](images/setup/13-code-access-add-repository.png)

**1** *Build + configure › Context › Code access* · **2** *GitHub* tab · **3** *Add repository*.

### 3.2 Repository URL

![Add repositories dialog with GitHub, the repository URL and New connection](images/setup/14-code-access-repository-url.png)

**1** *GitHub* · **2** The repository URL · **3** *New connection*. The note means that every repository you add later from this owner uses the same credential. The token still reads only the repository you chose in 2.3 · **4** *Next* stays disabled until you connect.

### 3.3 Paste the token and connect

![Connection method Personal access token, the Provide PAT field and Connect](images/setup/15-code-access-pat-connect.png)

**1** *Personal access token (PAT)* · **2** Paste the token in *Provide PAT* (covered here) · **3** *Connect*.

With a GitHub App, choose *Use your GitHub App* instead and fill in its fields ([1.7](#17-after-the-app-exists-not-shown-here)).

### 3.4 Connected

![Connected using existing credential: PAT for github.com, and Next enabled](images/setup/16-code-access-connected.png)

**1** *Connected using existing credential: PAT for github.com* · **2** *Next* is now enabled.

This screen shows the lab's existing connection selected. It is the same state you reach after a successful *Connect*.

### 3.5 Name the repository and save

![Repository row expanded with Display name, Add description, auto-register skills off and Save](images/setup/17-code-access-name-save.png)

**1** Expand the repository row · **2** *Display name* · **3** *Add description* · **4** Leave *Auto-register skills from this repository* off, so the agent only uses this case's skill · **5** *Save*.

### 3.6 The saved repository

![Code access list with the repository, its PAT connection and Last synced](images/setup/18-code-access-saved-row.png)

**1** Repository name and URL · **2** *Connection*: *PAT for contoso* · **3** *Last synced*. Right after you save it says *Never*. It fills in after the first sync.

**Expected result:** the repository is in the list with its connection. A saved row does not prove that the agent can read a file; section 4 checks that.

## 4. Check that the agent can read the code

**What you do and why:** you ask a read-only question about one file and look for the card that shows the agent read it.

### 4.1 Ask about one file

![New chat with a read-only question about the repository root and one file](images/setup/19-chat-code-question.png)

**1** *New chat* · **2** A read-only question that names one file · **3** Send.

With this case's example code, for instance:

```text
Which files are in the root of the approved repository, and what does example-functions/function_app.py do? Read only. Do not change anything.
```

### 4.2 The read card

![Chat card Read workloads.js with 99 lines](images/setup/20-chat-read-file.png)

**1** A *Read …* card for the file · **2** The number of lines read.

### 4.3 Where the file came from

![Expanded Read card with the path of the file inside the connected repository](images/setup/21-chat-read-file-card.png)

**1** The expanded card · **2** The path inside the connected repository.

**Expected result:** a *Read …* card with a path inside your repository. The lab repository held JavaScript Functions; with this case's example you see a Python file. The question in 4.1 was typed for the screenshot. The lab asked it in another language, so the written answer is cropped out.

## 5. Logs connector: open it, but do not save it

**What you do and why:** the portal offers a *Logs* connector for Application Insights. Saving it gives the agent **Reader on the whole resource group** (5.4). This case does not need it, because the agent already reads the component with Monitoring Reader. Walk through it once to see the warning, then cancel.

### 5.1 Open Logs

![Sources bar expanded with the Logs card Not configured](images/setup/22-logs-connector-start.png)

**1** Expand the sources bar · **2** The *Logs* card, *Not configured*.

### 5.2 Choose Application Insights

![Configure logging provider with Application Insights selected](images/setup/23-logs-connector-provider.png)

**1** *Application Insights* · **2** *Next*.

### 5.3 Pick the application's resource

![Application Insights connector form with name, resource group and the application's resource](images/setup/24-logs-connector-resource.png)

**1** Connector name · **2** Resource group · **3** The **application's** Application Insights (`appi-contoso-functions`), not the agent's own (`sre-agent-contoso-…-app-insights`).

### 5.4 Read the warning

![Notice: when you save, the agent is granted the Reader role on the resource group](images/setup/25-logs-connector-reader-warning.png)

**1** The selected resource · **2** *When you save, the agent is granted the Reader role on rg-contoso-functions* · **3** The managed identity that would receive the role.

### 5.5 Cancel

![Review step with Add connector not clicked and Cancel](images/setup/26-logs-connector-cancel.png)

**1** The summary · **2** Do not click *Add connector* · **3** *Cancel*.

**Expected result:** *Logs* stays *Not configured*. That is correct for this case.

## 6. Check the agent's own read of Application Insights

**What you do and why:** you confirm that the agent reads the telemetry with its managed identity, without your credentials.

### 6.1 Ask for the counts

![New chat with a read-only question about requests, failures and exceptions of both apps](images/setup/27-chat-telemetry-question.png)

**1** A read-only question about both apps since a date · **2** Send.

```text
Using Application Insights, how many requests, failures and exceptions have <FUNCTION_APP> and <WEB_APP> had since <DATE>? Read only. Use the agent's identity; do not run commands with my credentials.
```

### 6.2 Decline a request for your credentials

![Authorization required card, declined, for a command that would read app settings](images/setup/28-chat-obo-request-declined.png)

**1** *Authorization required … Medium risk*: the agent asks to run a command with **your** credentials · **2** Declined: choose *Cancel*, not *Grant permissions* · **3** The command it wanted to run, which reads app settings.

The report does not need app settings, and the agent should not act with your account.

### 6.3 Requests per app

![Trace of the answer: a GetImpact call with the time window and the request totals per app](images/setup/29-chat-telemetry-totals.png)

**1** A *GetImpact* call in the answer's trace · **2** The time window · **3** `func-contoso-a`: 17 requests · **4** `web-contoso-01`: 18 requests.

### 6.4 Failures for one app

![GetImpact call filtered on the web app and success false: 7 of 18 requests failed](images/setup/30-chat-telemetry-failures.png)

**1** Another *GetImpact* call · **2** Its filters: the web app, `success="false"`, table `requests` · **3** 7 of 18 requests failed.

**Expected result:** counts per app, read with the agent's identity, and no request for your credentials accepted. The numbers come from the lab, not from the [sample report](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/weekly-review.html). The question in 6.1 was typed for the screenshot; 6.2 to 6.4 are crops of the lab's run.

Back to [Configure the specialist](README.md#configure-the-specialist).
