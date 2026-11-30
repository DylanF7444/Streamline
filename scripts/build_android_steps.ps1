param()

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$androidProject = Join-Path $repoRoot 'mobile/android'
$outputDirectory = Join-Path $repoRoot 'dist/android'

if (-not $env:JAVA_HOME -or -not (Test-Path -LiteralPath (Join-Path $env:JAVA_HOME 'bin/java.exe'))) {
    throw 'Set JAVA_HOME to a JDK 17 installation before building.'
}
if (-not $env:ANDROID_HOME -or -not (Test-Path -LiteralPath $env:ANDROID_HOME)) {
    throw 'Set ANDROID_HOME to an Android SDK installation with platform 36 and build tools 35.0.0.'
}

Push-Location -LiteralPath $androidProject
try {
    & ./gradlew.bat --no-daemon :app:testDebugUnitTest :app:lintDebug :app:assembleDebug
    if ($LASTEXITCODE -ne 0) { throw 'Android tests, lint, or APK build failed.' }
    $apk = Join-Path $androidProject 'app/build/outputs/apk/debug/app-debug.apk'
    New-Item -ItemType Directory -Force -Path $outputDirectory | Out-Null
    $outputApk = Join-Path $outputDirectory 'PersonalHubSteps-debug.apk'
    Copy-Item -LiteralPath $apk -Destination $outputApk -Force
    Copy-Item -LiteralPath $apk -Destination (Join-Path $outputDirectory 'PersonalHubCompanion-debug.apk') -Force
    $publicationConfigPath = Join-Path $repoRoot 'packaging/android-drive-publication.json'
    if (Test-Path -LiteralPath $publicationConfigPath) {
        $publicationConfig = Get-Content -LiteralPath $publicationConfigPath -Raw | ConvertFrom-Json
        $companionApk = Join-Path $outputDirectory 'PersonalHubCompanion-debug.apk'
        $androidBuildText = Get-Content -LiteralPath (Join-Path $androidProject 'app/build.gradle.kts') -Raw
        $versionName = [regex]::Match($androidBuildText, 'versionName\s*=\s*"([^"]+)"').Groups[1].Value
        $versionCode = [regex]::Match($androidBuildText, 'versionCode\s*=\s*(\d+)').Groups[1].Value
        if (-not $versionName -or -not $versionCode) { throw 'Cannot identify the APK version for publication.' }
        $uploadManifest = [ordered]@{
            status = 'upload_required'
            account_email = $publicationConfig.account_email
            file_id = $publicationConfig.file_id
            file_name = $publicationConfig.file_name
            mime_type = $publicationConfig.mime_type
            folder_id = $publicationConfig.folder_id
            folder_url = $publicationConfig.folder_url
            file_url = $publicationConfig.file_url
            apk_path = $companionApk
            version_name = $versionName
            version_code = [int]$versionCode
            size_bytes = (Get-Item -LiteralPath $companionApk).Length
            sha256 = (Get-FileHash -LiteralPath $companionApk -Algorithm SHA256).Hash.ToLowerInvariant()
            built_at_utc = [DateTime]::UtcNow.ToString('o')
        }
        $manifestPath = Join-Path $outputDirectory 'drive-upload.json'
        $uploadManifest | ConvertTo-Json | Set-Content -LiteralPath $manifestPath -Encoding UTF8
        Write-Output "Drive publication pending: $manifestPath"
        Write-Output "Replace the stable APK using the connected Drive account: $($publicationConfig.account_email)"
    }
    Write-Output "Installable debug APK: $outputApk"
    Get-FileHash -LiteralPath $outputApk -Algorithm SHA256
} finally {
    Pop-Location
}
