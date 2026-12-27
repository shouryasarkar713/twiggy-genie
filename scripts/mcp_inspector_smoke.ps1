# Full ordering flow through the official MCP Inspector CLI against a running server.
# Usage: python -m app   (in another terminal), then:  ./scripts/mcp_inspector_smoke.ps1
param([string]$Base = "http://127.0.0.1:8000")

$token = (Invoke-RestMethod -Method Post -Uri "$Base/api/eval/token" -ContentType application/json -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}').token

function Invoke-Tool([string]$Name, [string]$Arg, [switch]$Write) {
  $extra = @("--method", "tools/call", "--tool-name", $Name)
  if ($Arg) { $extra += @("--tool-arg", $Arg) }
  if ($Write) { $extra += @("--tool-arg", "idempotency_key=smoke-$([guid]::NewGuid())") }
  (npx -y "@modelcontextprotocol/inspector@2.20.0" --cli "$Base/mcp" --transport http --header "Authorization: Bearer $token" @extra | Out-String) | ConvertFrom-Json
}

"tools: " + (((npx -y "@modelcontextprotocol/inspector@2.20.0" --cli "$Base/mcp" --transport http --header "Authorization: Bearer $token" --method tools/list | Out-String) | ConvertFrom-Json).tools.name -join ", ")
$r = Invoke-Tool add_to_cart "dish_id=D0005" -Write; "add_to_cart ok=$($r.structuredContent.ok) total=$($r.structuredContent.cart.total)"
$r = Invoke-Tool place_order "confirmation_id=made-up" -Write; if ($r.structuredContent.error.code -ne "INVALID_CONFIRMATION") { exit 1 }; "place_order without preview: isError=$($r.isError) code=$($r.structuredContent.error.code)"
$p = Invoke-Tool preview_order; $c = $p.structuredContent.preview.confirmation_id; "preview_order ok=$($p.structuredContent.ok)"
$o = Invoke-Tool place_order "confirmation_id=$c" -Write; $id = $o.structuredContent.order.id; "place_order status=$($o.structuredContent.order.status)"
"track_order status=$((Invoke-Tool track_order "order_id=$id").structuredContent.order.status)"
"cancel_order status=$((Invoke-Tool cancel_order "order_id=$id" -Write).structuredContent.order.status)"

# fail the run if any step did not do what it should
if ($o.structuredContent.order.status -ne "PLACED" -or $r.structuredContent.ok -eq $null) { exit 1 }
