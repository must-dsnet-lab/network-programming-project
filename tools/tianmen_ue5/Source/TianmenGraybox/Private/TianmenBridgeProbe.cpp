#include "TianmenBridgeProbe.h"

#include "Dom/JsonObject.h"
#include "Engine/World.h"
#include "HAL/PlatformMisc.h"
#include "IPAddress.h"
#include "Serialization/JsonSerializer.h"
#include "SocketSubsystem.h"
#include "Sockets.h"
#include "TianmenDriveModel.h"
#include "TianmenGrayboxTruck.h"

namespace
{
struct FInitialPose
{
    FVector RoadCm;
    double Yaw;
};

bool ReadPose(const FJsonObject& Snapshot, const TCHAR* Key, bool bLoaded, FInitialPose& Pose)
{
    const TSharedPtr<FJsonObject>* Value = nullptr;
    if (!Snapshot.TryGetObjectField(Key, Value) || !Value || !Value->IsValid()) { return false; }
    const FJsonObject& Car = **Value;
    double Length, Width, Station, Speed;
    bool bParked, bCargo;
    FString Task;
    const auto& Geometry = TianmenDrive::TwinTruck;
    return Car.TryGetNumberField(TEXT("x_cm"), Pose.RoadCm.X)
        && Car.TryGetNumberField(TEXT("y_cm"), Pose.RoadCm.Y)
        && Car.TryGetNumberField(TEXT("z_cm"), Pose.RoadCm.Z)
        && !Pose.RoadCm.ContainsNaN() && Pose.RoadCm.SizeSquared() < 1.e12
        && Car.TryGetNumberField(TEXT("yaw_deg"), Pose.Yaw) && FMath::Abs(Pose.Yaw) <= 180.0
        && Car.TryGetNumberField(TEXT("s_m"), Station) && Station == (bLoaded ? 5175.0 : 5950.0)
        && Car.TryGetNumberField(TEXT("length_m"), Length) && FMath::IsNearlyEqual(100.0 * Length, Geometry.BodyLengthCm, 0.01)
        && Car.TryGetNumberField(TEXT("width_m"), Width) && FMath::IsNearlyEqual(100.0 * Width, Geometry.BodyWidthCm, 0.01)
        && Car.TryGetNumberField(TEXT("speed_mps"), Speed) && Speed == 0.0
        && Car.TryGetBoolField(TEXT("parking_brake"), bParked) && bParked
        && Car.TryGetBoolField(TEXT("loaded"), bCargo) && bCargo == bLoaded
        && Car.TryGetStringField(TEXT("task"), Task) && Task == (bLoaded ? TEXT("unload") : TEXT("load"));
}

bool RequestSnapshot(FInitialPose& A, FInitialPose& B)
{
    const FString Token = FPlatformMisc::GetEnvironmentVariable(TEXT("ROVER_UE_BRIDGE_TOKEN"));
    const FString PortText = FPlatformMisc::GetEnvironmentVariable(TEXT("ROVER_UE_BRIDGE_PORT"));
    if (Token.Len() != 32 || PortText.IsEmpty() || PortText.Len() > 5 || !PortText.IsNumeric()) { return false; }
    for (TCHAR Digit : Token)
    {
        if (!FChar::IsHexDigit(Digit)) { return false; }
    }
    const int32 Port = FCString::Atoi(*PortText);
    ISocketSubsystem* Net = ISocketSubsystem::Get(PLATFORM_SOCKETSUBSYSTEM);
    if (!Net || Port <= 0 || Port > 65535) { return false; }
    auto Endpoint = Net->CreateInternetAddr(FNetworkProtocolTypes::IPv4);
    Endpoint->SetLoopbackAddress();
    Endpoint->SetPort(0);
    auto Socket = Net->CreateUniqueSocket(NAME_DGram, TEXT("TianmenLocalProbe"), FNetworkProtocolTypes::IPv4);
    if (!Socket || !Socket->Bind(*Endpoint) || !Socket->SetNonBlocking(true)) { return false; }
    Endpoint->SetPort(Port);
    auto Peer = Net->CreateInternetAddr(FNetworkProtocolTypes::IPv4);
    const FString Request = FString::Printf(TEXT("{\"v\":1,\"kind\":\"probe\",\"seq\":1,\"token\":\"%s\"}"), *Token);
    FTCHARToUTF8 Bytes(*Request);
    for (int32 Attempt = 0; Attempt < 5; ++Attempt)
    {
        int32 Sent = 0;
        if (!Socket->SendTo(reinterpret_cast<const uint8*>(Bytes.Get()), Bytes.Length(), Sent, *Endpoint)
            || Sent != Bytes.Length() || !Socket->Wait(ESocketWaitConditions::WaitForRead, FTimespan::FromMilliseconds(250)))
        {
            continue;
        }
        uint8 Buffer[4097];
        int32 Count = 0;
        if (!Socket->RecvFrom(Buffer, sizeof(Buffer), Count, *Peer) || Count < 1 || Count > 4096 || !(*Peer == *Endpoint))
        {
            continue;
        }
        const FUTF8ToTCHAR Text(reinterpret_cast<const ANSICHAR*>(Buffer), Count);
        const FString Packet(Text.Length(), Text.Get());
        TSharedPtr<FJsonObject> Snapshot;
        FString Echo, Kind, Route;
        double Version, Sequence;
        if (FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Packet), Snapshot) && Snapshot.IsValid()
            && Snapshot->TryGetStringField(TEXT("token"), Echo) && Echo.Equals(Token, ESearchCase::CaseSensitive)
            && Snapshot->TryGetNumberField(TEXT("v"), Version) && Version == 1
            && Snapshot->TryGetNumberField(TEXT("seq"), Sequence) && Sequence == 1
            && Snapshot->TryGetStringField(TEXT("kind"), Kind) && Kind == TEXT("snapshot")
            && Snapshot->TryGetStringField(TEXT("route"), Route) && Route == TEXT("short")
            && ReadPose(*Snapshot, TEXT("a"), true, A) && ReadPose(*Snapshot, TEXT("b"), false, B))
        {
            return true;
        }
    }
    return false;
}
}

bool RunTianmenBridgeProbe(ATianmenGrayboxTruck& Truck)
{
    FInitialPose A, B;
    if (!RequestSnapshot(A, B) || !Truck.PlaceOnRoad(A.RoadCm, A.Yaw, true)) { return false; }
    FActorSpawnParameters Spawn;
    Spawn.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
    auto* Other = Truck.GetWorld()->SpawnActor<ATianmenGrayboxTruck>(ATianmenGrayboxTruck::StaticClass(),
        B.RoadCm + FVector(0, 0, TianmenDrive::BodyCenterHeightCm), FRotator(0, B.Yaw, 0), Spawn);
    if (!Other || !Other->PlaceOnRoad(B.RoadCm, B.Yaw, true)) { return false; }
    UE_LOG(LogTemp, Display, TEXT("Short delivery on road: A unload %s B load %s"),
        *Truck.GetActorLocation().ToCompactString(), *Other->GetActorLocation().ToCompactString());
    return Truck.IsParked() && Other->IsParked() && Truck.HasRoadSupport() && Other->HasRoadSupport();
}
